"""Explicit administrator retention with bound previews and durable count-only jobs."""
import asyncio,hashlib,json,math,secrets,shutil,time
from pathlib import Path
from . import store as s,users
from .storage_native import NativeStorage

KEYS=('packagingProjects','imageProjects','messages','reports','images','tools','files','bytes')
def empty():return dict.fromkeys(KEYS,0)
def add(target,value):
    for key in KEYS:target[key]+=int(value.get(key,0))
    return target
def keep_count(value):
    if type(value) is not int or not 1<=value<=10000:raise ValueError('每位使用者保留的项目数需为 1–10000 的整数')
    return value
def disk():
    d=shutil.disk_usage(s.ROOT);return {'totalBytes':d.total,'freeBytes':d.free,'usedBytes':d.used}

class StorageRetention:
    def __init__(self,studio,pool):
        self.studio,self.pool=studio,pool;self.locked=False;self.in_flight=0;self.previews={};self.task=None
    def init(self):
        with s.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS storage_users (user_id TEXT PRIMARY KEY REFERENCES users(id),counts TEXT NOT NULL,last_cleanup REAL);
            CREATE TABLE IF NOT EXISTS storage_jobs (id TEXT PRIMARY KEY,admin_id TEXT NOT NULL,keep_count INTEGER NOT NULL,status TEXT NOT NULL,phase TEXT NOT NULL,progress TEXT NOT NULL,deleted TEXT NOT NULL,disk_before TEXT,disk_after TEXT,events TEXT NOT NULL,error TEXT,created REAL NOT NULL,completed REAL,skipped INTEGER NOT NULL DEFAULT 0);''')
            db.execute("UPDATE storage_jobs SET status='interrupted',phase='completed',completed=?,error='服务重启中断了清理，已完成的数量保留。请重新预览后继续。' WHERE status IN ('queued','running')",(time.time(),))
    def rows(self):
        return s.query('''SELECT p.*,EXISTS(SELECT 1 FROM image_workspaces i WHERE i.project_id=p.id) AS is_image,
            (SELECT MAX(created) FROM messages WHERE project_id=p.id) AS message_at,
            (SELECT MAX(created) FROM exports WHERE project_id=p.id) AS report_at,
            (SELECT MAX(created) FROM generated_images WHERE project_id=p.id) AS image_at,
            (SELECT MAX(updated) FROM converter_jobs WHERE project_id=p.id) AS conversion_at
            FROM projects p''')
    def busy_users(self):
        busy=set()
        for row in s.query('SELECT id FROM users'):
            if self.pool.user_busy(row['id']):busy.add(row['id'])
        for row in s.query("SELECT DISTINCT p.user_id FROM projects p JOIN messages m ON m.project_id=p.id WHERE m.status IN ('running','streaming','sending','starting','retrying','queued','pending')"):
            busy.add(row['user_id'])
        for row in s.query("SELECT DISTINCT user_id FROM converter_jobs WHERE status IN ('queued','running','starting','retrying','pending')"):busy.add(row['user_id'])
        for pending in list(self.studio.pending.values()):
            try:busy.add(s.project(pending['project_id'])['user_id'])
            except ValueError:pass
        for uid,lock in list(self.pool.locks.items()):
            if lock.locked():busy.add(uid)
        rendering={pid for pid,lock in list(self.studio.render_locks.items()) if lock.locked()}
        for row in self.rows():
            if row['id'] in rendering:busy.add(row['user_id'])
        if any(pid not in {p['id'] for p in self.rows()} for pid in self.studio.active):
            busy.update(p['id'] for p in s.query('SELECT id FROM users'))
        return busy
    def latest(self,row):
        values=[row.get(k) or 0 for k in ('created','updated','message_at','report_at','image_at','conversion_at')]
        folder=s.PROJECTS/row['id']
        if folder.exists():
            for item in [folder,*folder.rglob('*')]:
                if item.is_symlink():raise ValueError('项目包含链接，不能自动清理')
                values.append(item.stat().st_mtime)
        if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in values):raise ValueError('项目活动时间无效')
        return max(values)
    def plan(self,count,allowed=None,cutoff=None):
        rows=self.rows();groups={};busy=self.busy_users();candidates=[];skipped=0
        for row in rows:
            row['latest']=self.latest(row);groups.setdefault(row['user_id'],[]).append(row)
        for group in groups.values():
            ordered=sorted(group,key=lambda p:(p['latest'],p['id']),reverse=True)
            for row in ordered[count:]:
                if allowed is not None and row['id'] not in allowed:continue
                if row['user_id'] in busy or cutoff is not None and row['latest']>cutoff:skipped+=1;continue
                row['job_ids']=[j['id'] for j in s.query('SELECT id FROM converter_jobs WHERE project_id=?',(row['id'],))]
                candidates.append(row)
        return {'projects':candidates,'skipped':skipped}
    def counts(self,row):
        value=empty();value['imageProjects' if row['is_image'] else 'packagingProjects']=1
        for key,table in [('messages','messages'),('reports','exports'),('images','generated_images')]:
            value[key]=s.query('SELECT count(*) AS n FROM '+table+' WHERE project_id=?',(row['id'],),one=True)['n']
        value['tools']=s.query("SELECT count(*) AS n FROM messages WHERE project_id=? AND role='tool'",(row['id'],),one=True)['n']
        return value
    def native(self,include_legacy=True,excluded_users=()):
        return NativeStorage(s.ROOT,legacy_home=self.studio.accounts.active_home if include_legacy and self.studio.accounts.enabled else None,backups=s.ROOT/'storage-backups',excluded_users=excluded_users)
    async def preview(self,count,admin):
        count=keep_count(count)
        if self.locked:raise ValueError('已有清理正在执行，请等待完成')
        at=time.time();plan=await asyncio.to_thread(self.plan,count,None,at);counts=empty()
        for row in plan['projects']:add(counts,self.counts(row))
        busy=self.busy_users()
        info=await asyncio.to_thread(self.native(not busy,busy).inspect,plan['projects'],at,True)
        counts['files']=int(info.get('files',0));counts['bytes']=int(info.get('bytes',0))
        token=secrets.token_urlsafe(32);self.previews={k:v for k,v in self.previews.items() if v['expires']>at}
        if len(self.previews)>=50:self.previews.pop(next(iter(self.previews)))
        self.previews[token]={'admin':admin,'count':count,'ids':{p['id'] for p in plan['projects']},'fingerprints':{p['id']:self.fingerprint(p) for p in plan['projects']},'cutoff':at,'expires':at+600,'skipped':plan['skipped']}
        return {'previewToken':token,'keepCount':count,'counts':counts,'estimatedBytes':counts['bytes'],'skippedActiveProjects':plan['skipped'],'expiresAt':at+600}
    def fingerprint(self,p):
        return hashlib.sha256(json.dumps({k:p.get(k) for k in ('id','user_id','thread_id','latest','message_at','image_at','report_at','conversion_at')},sort_keys=True).encode()).hexdigest()
    def job(self,jid):
        row=s.query('SELECT * FROM storage_jobs WHERE id=?',(jid,),one=True)
        if not row:raise ValueError('清理记录不存在')
        return {'id':row['id'],'keepCount':row['keep_count'],'status':row['status'],'phase':row['phase'],
                'progress':json.loads(row['progress']),'deleted':json.loads(row['deleted']),
                'diskBefore':json.loads(row['disk_before']) if row['disk_before'] else None,'diskAfter':json.loads(row['disk_after']) if row['disk_after'] else None,
                'events':json.loads(row['events']),'error':row['error'],'createdAt':row['created'],'completedAt':row['completed'],'skippedActiveProjects':row['skipped']}
    def status(self):
        history=[self.job(r['id']) for r in s.query('SELECT id FROM storage_jobs ORDER BY created DESC LIMIT 30')];people=[]
        rows=self.rows()
        for user in users.catalog():
            current=empty()
            for row in rows:
                if row['user_id']!=user['id']:continue
                add(current,self.counts(row))
                folder=s.PROJECTS/row['id']
                if folder.is_dir() and not folder.is_symlink():
                    for file in folder.rglob('*'):
                        try:
                            if file.is_file() and not file.is_symlink():
                                info=file.stat()
                                if info.st_nlink==1:current['files']+=1;current['bytes']+=info.st_size
                        except FileNotFoundError:pass
            stored=s.query('SELECT * FROM storage_users WHERE user_id=?',(user['id'],),one=True)
            deleted=json.loads(stored['counts']) if stored else empty()
            people.append({'userId':user['id'],'username':user['username'],'retained':current,'deleted':deleted,'total':add(dict(current),deleted),'lastCleanupAt':stored['last_cleanup'] if stored else None})
        return {'disk':disk(),'activeJob':next((j for j in history if j['status'] in ('queued','running')),None),'history':history,'users':people,'defaultKeepCount':10,'semantics':'perUserProjectCount'}
    def update(self,jid,**patch):
        allowed={'status','phase','progress','deleted','disk_after','error','completed','skipped','events'}
        with s.connect() as db:
            for key,value in patch.items():
                if key not in allowed:raise ValueError('Invalid job field')
                db.execute('UPDATE storage_jobs SET '+key+'=? WHERE id=?',(json.dumps(value,ensure_ascii=False) if key in ('progress','deleted','disk_after','events') else value,jid))
    def event(self,jid,text,**patch):
        events=self.job(jid)['events'][-119:]+[{'time':time.time(),'message':text}];self.update(jid,events=events,**patch)
    async def start(self,count,token,admin):
        count=keep_count(count);preview=self.previews.get(token) if isinstance(token,str) else None
        if self.locked or self.in_flight:raise ValueError('已有清理或文件写入正在进行，请稍后重新预览')
        if not preview or preview['admin']!=admin or preview['count']!=count or preview['expires']<=time.time():raise ValueError('清理预览已过期或范围已改变，请重新预览')
        if self.studio.accounts.login_public()['status'] in ('starting','pending','verifying'):raise ValueError('请先完成或取消 GPT 账号授权，再清理数据')
        self.previews.pop(token);self.locked=True;jid=s.uid();at=time.time()
        try:
            s.execute('INSERT INTO storage_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(jid,admin,count,'queued','queued',json.dumps({'completed':0,'total':len(preview['ids'])}),json.dumps(empty()),json.dumps(disk()),None,json.dumps([{'time':at,'message':'清理已排队，执行前会重新核对保留范围和运行任务'}]),None,at,None,preview['skipped']))
            self.task=asyncio.create_task(self.execute(jid,preview));return self.job(jid)
        except BaseException:self.locked=False;raise
    def aggregate(self,db,uid,counts):
        row=db.execute('SELECT counts FROM storage_users WHERE user_id=?',(uid,)).fetchone();value=add(json.loads(row['counts']) if row else empty(),counts)
        db.execute('INSERT INTO storage_users VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET counts=excluded.counts,last_cleanup=excluded.last_cleanup',(uid,json.dumps(value),time.time()))
    def delete_web(self,row,counts,jid,deleted,completed,total):
        with s.connect() as db:
            db.execute('PRAGMA secure_delete=ON');db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT user_id,thread_id FROM projects WHERE id=?',(row['id'],)).fetchone()
            if not current or current['user_id']!=row['user_id'] or current['thread_id']!=row['thread_id']:raise ValueError('项目归属发生变化')
            tables=db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            for table in tables:
                name=table['name']
                if name in ('projects','sqlite_sequence'):continue
                # Only tables whose declared project_id references projects are content children.
                foreign=db.execute('PRAGMA foreign_key_list("'+name.replace('"','""')+'")').fetchall()
                if any(f['table']=='projects' and f['from']=='project_id' for f in foreign):db.execute('DELETE FROM "'+name.replace('"','""')+'" WHERE project_id=?',(row['id'],))
            db.execute('DELETE FROM projects WHERE id=?',(row['id'],));self.aggregate(db,row['user_id'],counts)
            db.execute('UPDATE storage_jobs SET deleted=?,progress=? WHERE id=?',(json.dumps(add(dict(deleted),counts)),json.dumps({'completed':completed+1,'total':total}),jid))
    async def execute(self,jid,preview):
        deleted=empty();completed=0;total=len(preview['ids']);partial=False;master_stopped=False;watching=False
        try:
            self.event(jid,'正在复核最近项目排序、转换队列和运行任务',status='running',phase='planning')
            async with self.studio.start_lock:
                plan=await asyncio.to_thread(self.plan,preview['count'],preview['ids'],preview['cutoff'])
                eligible=[p for p in plan['projects'] if self.fingerprint(p)==preview['fingerprints'].get(p['id'])]
                skipped=preview['skipped']+total-len(eligible);self.update(jid,skipped=skipped);partial=skipped>0
                # Legacy home is shared: never pause its credential broker while any user task runs.
                busy=self.busy_users();use_legacy=not busy
                native=self.native(use_legacy,busy)
                inspection=await asyncio.to_thread(native.inspect,eligible,preview['cutoff'],True)
                affected=set(inspection.get('affectedUserIds',[]))|{p['user_id'] for p in eligible}
                for uid in affected:
                    if uid in self.busy_users():raise ValueError('使用者运行状态发生变化，请重新预览')
                    await self.pool.drop(uid)
                watcher=getattr(self.studio,'watcher',None)
                if watcher and not watcher.done():
                    watching=True;watcher.cancel();await asyncio.gather(watcher,return_exceptions=True)
                fresh=await asyncio.to_thread(self.plan,preview['count'],preview['ids'],preview['cutoff'])
                still_allowed={p['id']:p for p in fresh['projects'] if self.fingerprint(p)==preview['fingerprints'].get(p['id'])}
                eligible=[still_allowed[p['id']] for p in eligible if p['id'] in still_allowed]
                skipped=preview['skipped']+total-len(eligible);self.update(jid,skipped=skipped);partial=partial or skipped>0
                if use_legacy and self.studio.accounts.enabled:
                    await self.studio.rpc.stop();self.studio.connected=False;master_stopped=True
                self.event(jid,'正在删除保留范围外的项目文件、图片、交付和原生会话',phase='deleting')
                for row in eligible:
                    if row['user_id'] in self.busy_users():partial=True;continue
                    try:
                        counts=self.counts(row);info=await asyncio.to_thread(native.purge,[row],preview['cutoff'],False)
                        if info.get('skipped') or info.get('pendingCleanup'):partial=True;continue
                        partial=partial or bool(info.get('pendingNativeReclaim'))
                        counts['files']=int(info.get('files',0));counts['bytes']=int(info.get('bytes',0))
                        await asyncio.to_thread(self.delete_web,row,counts,jid,deleted,completed,total);add(deleted,counts);completed+=1
                        for cache in (self.studio.previews,self.studio.seen,self.studio.render_locks,self.studio.project_operations):cache.pop(row['id'],None)
                        await self.studio.broadcast(row['id'],{'type':'deleted'})
                        self.update(jid,progress={'completed':completed,'total':total},deleted=deleted)
                    except Exception:
                        partial=True;self.event(jid,'部分项目受保护或未能完成清理；原记录保留，可重新预览后重试')
                self.event(jid,'正在回收旧项目遗留文件、历史内容备份和数据库空闲页',phase='compacting')
                info=await asyncio.to_thread(native.purge,[],preview['cutoff'],True)
                partial=partial or bool(info.get('pendingCleanup')) or bool(info.get('pendingNativeReclaim')) or not use_legacy
                deleted['files']+=int(info.get('files',0));deleted['bytes']+=int(info.get('bytes',0))
                with s.connect() as db:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                    size=s.DB.stat().st_size
                    if not self.studio.active and disk()['freeBytes']>size*2+64*1024**2:db.execute('VACUUM')
                    if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('数据库检查未通过')
            self.event(jid,'清理完成，仅保留使用数量汇总' if not partial else '清理已结束，运行中的使用者或部分内容已跳过，可重新预览后继续',status='partial' if partial else 'completed',phase='completed',deleted=deleted,progress={'completed':total,'total':total},disk_after=disk(),completed=time.time(),error='部分内容已跳过或未完成' if partial else None)
            users.audit(self.job_admin(jid),'storage.cleanup',json.dumps({'keepCount':preview['count'],'deleted':deleted}))
        except asyncio.CancelledError:
            self.event(jid,'服务关闭中断清理，已完成的数量保留',status='interrupted',phase='completed',deleted=deleted,completed=time.time());raise
        except Exception:
            self.event(jid,'清理未能全部完成，已完成的数量保留，请重新预览',status='partial' if completed else 'failed',phase='completed',deleted=deleted,disk_after=disk(),completed=time.time(),error='部分数据未完成，请重新预览后重试')
        finally:
            if master_stopped:
                try:
                    await self.studio.rpc.start();await self.studio.refresh();self.studio.connected=bool(self.studio.account);self.studio.error=None
                except Exception:self.studio.connected=False;self.studio.error='清理完成后授权连接暂不可用，请重新连接'
            if watching:self.studio.watcher=asyncio.create_task(self.studio.watch())
            self.locked=False
    def job_admin(self,jid):return s.query('SELECT admin_id FROM storage_jobs WHERE id=?',(jid,),one=True)['admin_id']

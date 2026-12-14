"""Per-user thread homes with centrally renewed ChatGPT authorization."""
import asyncio,json,os,re,shutil
from . import store as s,users
from .studio import Studio
from .rpc import CodexRPC

class ManagedRPC(CodexRPC):
    def __init__(self,runtime,pool,uid,aid,home):
        self.runtime,self.pool,self.uid,self.aid=runtime,pool,uid,aid
        super().__init__(self.receive,runtime.on_exit,home=home)
    async def start(self):
        await super().start()
        try:
            auth=await self.pool.master.accounts.access_tokens(self.aid)
            await self.request('account/login/start',{'type':'chatgptAuthTokens',**auth})
        except Exception:
            await super().stop();raise ValueError('分配的 GPT 授权不可用，请联系管理员')
    async def receive(self,msg):
        if msg.get('method')=='account/chatgptAuthTokens/refresh' and 'id' in msg:
            try:
                row=users.settings(self.uid)
                if not row['enabled'] or row['account_id']!=self.aid:raise ValueError('Assignment changed')
                auth=await self.pool.master.accounts.access_tokens(self.aid,force=True)
                if auth['chatgptAccountId']!=msg.get('params',{}).get('previousAccountId'):raise ValueError('Account changed')
                await self.send({'id':msg['id'],'result':auth})
            except Exception:await self.send({'id':msg['id'],'error':{'code':-32000,'message':'授权刷新失败，请联系管理员'}})
            return
        await self.runtime.on_message(msg)

class UserRuntimePool:
    def __init__(self,master):self.master=master;self.runtimes={};self.locks={};self.changing=set()
    def runtime(self,uid):
        if not self.master.accounts.enabled:return self.master
        row=users.settings(uid)
        if not row['enabled']:raise ValueError('此使用者已停用')
        aid=row['account_id']
        if not aid:raise ValueError('尚未分配 GPT 授权账号，请联系管理员')
        if self.master.accounts.reauthorizing(aid):raise ValueError('分配的 GPT 账号正在重新授权，请等待管理员完成或取消')
        self.master.accounts.record(aid)
        old=self.runtimes.get(uid)
        if old:
            if old.assignment!=aid:raise ValueError('授权分配正在更新，请稍后重试')
            return old
        home=s.ROOT/'user-runtimes'/uid
        if home.is_symlink():raise ValueError('使用者运行目录不可用')
        home.mkdir(mode=0o700,parents=True,exist_ok=True);os.chmod(home,0o700)
        runtime=Studio();runtime.user_id=uid;runtime.assignment=aid
        runtime.authorization_manager=self.master.accounts
        runtime.accounts.enabled=False;runtime.accounts.root=None
        runtime.rpc=ManagedRPC(runtime,self,uid,aid,home)
        for key in ('active','subscribers','render_locks','previews','seen','pending','start_lock','operation_lock','project_operations'):
            setattr(runtime,key,getattr(self.master,key))
        self.import_history(uid,home,runtime)
        self.runtimes[uid]=runtime;return runtime
    def import_history(self,uid,home,runtime):
        legacy=self.master.accounts.active_home
        for project in s.query('SELECT thread_id FROM projects WHERE user_id=? AND thread_id IS NOT NULL',(uid,)):
            tid=project['thread_id']
            if not re.fullmatch(r'[a-f0-9-]{36}',tid):continue
            existing=list((home/'sessions').rglob('*'+tid+'*.jsonl')) if (home/'sessions').is_dir() else []
            if existing:runtime.resume_paths[tid]=str(existing[0]);continue
            for file in (legacy/'sessions').rglob('*'+tid+'*.jsonl'):
                if file.is_symlink() or not file.is_file() or not file.resolve().is_relative_to(legacy.resolve()):continue
                with file.open('r',encoding='utf-8') as stream:meta=json.loads(stream.readline())
                if meta.get('type')!='session_meta' or meta.get('payload',{}).get('id')!=tid:continue
                target=home/file.relative_to(legacy);target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                shutil.copy2(file,target);os.chmod(target,0o600);runtime.resume_paths[tid]=str(target);break
    async def get(self,uid):
        async with self.locks.setdefault(uid,asyncio.Lock()):
            if uid in self.changing:raise ValueError('管理员正在更新授权分配，请稍后重试')
            runtime=self.runtime(uid)
            if runtime is not self.master and not runtime.connected:
                if runtime.watcher:await self.drop(uid);runtime=self.runtime(uid)
                await runtime.start()
                if not runtime.connected:raise ValueError('分配的 GPT 授权连接失败，请联系管理员')
            return runtime
    async def send(self,pid,*args):
        uid=s.project(pid)['user_id'];runtime=await self.get(uid)
        if uid in self.changing:raise ValueError('授权分配正在更新')
        return await runtime.send(pid,*args)
    def project_runtime(self,pid):return self.runtimes.get(s.project(pid)['user_id'],self.master)
    async def action(self,pid,name,*args):return await getattr(self.project_runtime(pid),name)(pid,*args)
    def user_busy(self,uid):
        pids={row['id'] for row in s.query('SELECT id FROM projects WHERE user_id=?',(uid,))}
        return any(pid in self.master.active or self.master.project_lock(pid).locked() for pid in pids) or self.master.operation_lock.locked()
    async def drop(self,uid):
        runtime=self.runtimes.pop(uid,None)
        if runtime:
            if runtime.watcher:runtime.watcher.cancel();await asyncio.gather(runtime.watcher,return_exceptions=True)
            await runtime.rpc.stop()
    async def stop(self):
        for uid,runtime in list(self.runtimes.items()):
            for pid in list(self.master.active):
                if s.project(pid)['user_id']==uid:
                    try:await runtime.interrupt(pid)
                    except RuntimeError:pass
            await self.drop(uid)

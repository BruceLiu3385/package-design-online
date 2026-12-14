"""Server-side ChatGPT login profiles; browsers receive metadata only.

Each login owns an isolated Codex home. Switching copies its private auth cache
into the existing runtime home, preserving all project thread histories.
"""
import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from .rpc import CodexRPC


def claims(token):
    try:
        return json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '==='))
    except (ValueError, IndexError, AttributeError):
        return {}


def identity(raw):
    value = json.loads(raw)
    tokens = value.get('tokens') or {}
    if value.get('auth_mode', 'chatgpt') != 'chatgpt' or not tokens.get('access_token') or not tokens.get('refresh_token'):
        raise ValueError('需要通过 ChatGPT 官方登录建立可续期的账号授权')
    data = claims(tokens.get('id_token', ''))
    auth = data.get('https://api.openai.com/auth') or {}
    account_id = tokens.get('account_id') or auth.get('chatgpt_account_id')
    if not account_id:
        raise ValueError('登录信息缺少账号标识')
    email = data.get('email', '')
    email_masked = email[:2] + '***@' + email.split('@')[-1] if '@' in email else 'ChatGPT 账号'
    return {'identity': hashlib.sha256(account_id.encode()).hexdigest(),
            'session': hashlib.sha256(tokens['refresh_token'].encode()).hexdigest(),
            'email_masked': email_masked, 'plan': auth.get('chatgpt_plan_type')}


def private_write(file, raw):
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if file.is_symlink() or file.parent.is_symlink():
        raise ValueError('账号目录不能使用符号链接')
    temp = file.with_name(file.name + '.' + secrets.token_hex(6) + '.tmp')
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, file)
        os.chmod(file, 0o600)
    finally:
        temp.unlink(missing_ok=True)


def limits_summary(result):
    bucket = (result.get('rateLimitsByLimitId') or {}).get('codex') or result.get('rateLimits') or {}
    windows = []
    for key in ('primary', 'secondary'):
        value = bucket.get(key)
        if value and isinstance(value.get('usedPercent'), (int, float)):
            windows.append({'used_percent': value['usedPercent'], 'remaining_percent': max(0, min(100, 100 - value['usedPercent'])),
                            'minutes': value.get('windowDurationMins'), 'resets_at': value.get('resetsAt')})
    exhausted = any(w['remaining_percent'] <= 0 for w in windows)
    # A missing usage response is unknown, never interpreted as zero usage.
    return {'windows': windows, 'exhausted': exhausted, 'available': not exhausted if windows else None}


class AccountManager:
    def __init__(self, studio, root=None, active_home=None):
        configured = root or os.environ.get('STUDIO_ACCOUNTS_DIR')
        self.enabled = bool(configured)
        self.root = Path(configured).resolve() if configured else None
        self.active_home = Path(active_home or os.environ.get('CODEX_HOME', '.codex')).resolve()
        self.studio = studio
        self.state = {'version': 1, 'active': None, 'accounts': []}
        self.lock = asyncio.Lock()
        self.login = None
        self.background = set()
        self.switching = False
        self.on_reauthorized = None

    def save(self):
        private_write(self.root / 'index.json', json.dumps(self.state, ensure_ascii=False, indent=2).encode())

    def record(self, aid):
        if not isinstance(aid, str) or not re.fullmatch(r'[a-f0-9]{32}', aid):
            raise ValueError('账号不存在')
        row = next((r for r in self.state['accounts'] if r['id'] == aid), None)
        if not row:
            raise ValueError('账号不存在')
        return row

    def home(self, aid):
        if not re.fullmatch(r'[a-f0-9]{32}', aid):
            raise ValueError('账号不存在')
        path = self.root / aid
        if path.is_symlink():
            raise ValueError('账号目录不可用')
        return path

    def import_file(self, source, label, active=False):
        raw = Path(source).read_bytes()
        meta = identity(raw)
        row = next((r for r in self.state['accounts'] if r.get('session') == meta['session']), None)
        if not row:
            row = {'id': secrets.token_hex(16), 'label': label, 'created': time.time(), 'status': 'unknown', 'checked': None, 'limits': None, **meta}
            self.state['accounts'].append(row)
        private_write(self.home(row['id']) / 'auth.json', raw)
        if active:
            self.state['active'] = row['id']
        self.save()
        return row

    def bootstrap(self):
        if not self.enabled:
            return
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        file = self.root / 'index.json'
        if file.exists():
            self.state = json.loads(file.read_text('utf-8'))
        active = self.active_home / 'auth.json'
        if active.exists():
            meta = identity(active.read_bytes())
            previous = next((r for r in self.state['accounts'] if r['id'] == self.state.get('active') and r['identity'] == meta['identity']), None)
            if previous:
                private_write(self.home(previous['id']) / 'auth.json', active.read_bytes())
                previous.update(meta); self.save()
            else:
                self.import_file(active, '服务器原账号', active=True)

    def public(self):
        if not self.enabled:
            return {'enabled': False, 'active_id': None, 'accounts': []}
        result = []
        for row in self.state['accounts']:
            item = {key: row.get(key) for key in ('id', 'label', 'email_masked', 'plan', 'created', 'status', 'checked', 'limits')}
            item['active'] = row['id'] == self.state['active']
            item['reauthorizing'] = self.reauthorizing(row['id'])
            result.append(item)
        return {'enabled': True, 'active_id': self.state['active'], 'accounts': result, 'login': self.login_public()}

    def observe_current(self):
        if not self.enabled or not self.state['active'] or self.switching:
            return
        row = self.record(self.state['active'])
        account = self.studio.account
        if account and self.studio.limits is not None:
            row['plan'] = account.get('plan')
            row['limits'] = limits_summary(self.studio.limits)
            row['status'] = 'exhausted' if row['limits']['exhausted'] else 'ready' if row['limits']['available'] else 'unknown'
            row['checked'] = time.time()
            self.save()

    async def probe(self, aid):
        row = self.record(aid)
        async def ignore(*args): pass
        rpc = CodexRPC(ignore, ignore, home=self.home(aid))
        try:
            await rpc.start()
            result = await rpc.request('account/read', {'refreshToken': False}, timeout=25)
            account = result.get('account')
            if not account or account.get('type') != 'chatgpt':
                raise ValueError('该账号需要重新授权')
            limits = await rpc.request('account/rateLimits/read', timeout=25)
            row['limits'] = limits_summary(limits)
            row['plan'] = account.get('planType')
            row['status'] = 'exhausted' if row['limits']['exhausted'] else 'ready' if row['limits']['available'] else 'unknown'
            row.update(identity((self.home(aid) / 'auth.json').read_bytes()))
            row['checked'] = time.time()
            self.save()
            return row
        except Exception:
            row['status'] = 'needs_login'; row['limits'] = None; row['checked'] = time.time(); self.save()
            raise ValueError('账号验证未通过，请重新授权；也可能是网络暂不可用')
        finally:
            await rpc.stop()

    async def refresh_all(self):
        async with self.lock:
            for row in self.state['accounts']:
                if row['id'] == self.state['active']:
                    self.studio.limits_refreshed = 0
                    await self.studio.refresh_limits()
                    self.observe_current()
                else:
                    try:
                        await self.probe(row['id'])
                    except ValueError:
                        pass
            return self.public()

    async def access_tokens(self, aid, force=False):
        """Only the application receives short-lived tokens; renewal is serialized."""
        async with self.lock:
            if self.reauthorizing(aid):raise ValueError('该授权账号正在重新授权，请完成或取消后重试')
            row=self.record(aid);current=aid==self.state['active']
            file=(self.active_home if current else self.home(aid))/'auth.json'
            async def ignore(*args):pass
            rpc=self.studio.rpc if current else CodexRPC(ignore,ignore,home=self.home(aid))
            try:
                if current and not self.studio.connected:
                    await rpc.stop();await rpc.start();self.studio.connected=True
                    try:await self.studio.refresh()
                    except Exception:
                        self.studio.connected=False;raise
                if not current:await rpc.start()
                value=json.loads(file.read_text());tokens=value.get('tokens') or {}
                expiry=claims(tokens.get('access_token','')).get('exp',0)
                if force or expiry and expiry<time.time()+300:
                    await rpc.request('account/read',{'refreshToken':True},timeout=8)
                    tokens=(json.loads(file.read_text()).get('tokens') or {})
                account=(await rpc.request('account/read',{'refreshToken':False},timeout=8)).get('account')
                if not account or account.get('type')!='chatgpt' or not tokens.get('access_token') or not tokens.get('account_id'):raise ValueError('授权已失效')
                if current:private_write(self.home(aid)/'auth.json',file.read_bytes())
                row.update(identity(file.read_bytes()));self.save()
                return {'accessToken':tokens['access_token'],'chatgptAccountId':tokens['account_id'],'chatgptPlanType':account.get('planType')}
            finally:
                if not current:await rpc.stop()

    async def switch(self, aid):
        if not self.enabled:
            raise ValueError('服务器尚未启用账号管理')
        async with self.lock:
            self.record(aid)
            async with self.studio.start_lock:
                if self.studio.active or self.studio.operations_busy():
                    raise ValueError('请等待当前设计或导出完成后再切换账号')
                async with self.studio.operation_lock:
                    if aid == self.state['active']:
                        return self.public()
                    await self.probe(aid)
                    target = (self.home(aid) / 'auth.json').read_bytes()
                    active_file = self.active_home / 'auth.json'
                    previous = self.state['active']
                    await self.studio.rpc.stop()
                    self.studio.connected = False
                    old = active_file.read_bytes() if active_file.exists() else None
                    try:
                        self.switching = True
                        if previous and old:
                            private_write(self.home(previous) / 'auth.json', old)
                        private_write(active_file, target)
                        self.studio.resumed.clear()
                        await self.studio.rpc.start()
                        await self.studio.refresh()
                        if not self.studio.account:
                            raise ValueError('登录不可用')
                        self.studio.connected = True; self.studio.error = None
                        self.state['active'] = aid; self.save(); self.switching = False; self.observe_current()
                        return self.public()
                    except Exception:
                        await self.studio.rpc.stop()
                        if old:
                            private_write(active_file, old)
                        else:
                            active_file.unlink(missing_ok=True)
                        self.state['active'] = previous; self.save()
                        self.switching = False
                        self.studio.resumed.clear()
                        try:
                            await self.studio.rpc.start(); await self.studio.refresh()
                            self.studio.connected = bool(self.studio.account)
                            self.studio.error = None
                        except Exception:
                            self.studio.connected = False
                            self.studio.error = '切换失败，原账号需要重新连接'
                        raise ValueError('切换未成功，已恢复原账号设置')

    def login_public(self):
        if not self.login:
            return {'status': 'idle'}
        return {key: self.login.get(key) for key in ('status', 'verification_url', 'user_code', 'expires_at', 'label', 'account_id', 'error', 'target_account_id') if key in self.login}

    def reauthorizing(self, aid):
        return bool(self.login and self.login.get('target_account_id')==aid and self.login['status'] in ('starting','pending','verifying'))

    def schedule(self, coroutine):
        task = asyncio.create_task(coroutine); self.background.add(task)
        task.add_done_callback(self.background.discard)

    async def start_login(self, label, target_account_id=None):
        if not self.enabled:
            raise ValueError('服务器尚未启用账号管理')
        async with self.lock:
            if target_account_id:self.record(target_account_id)
            if self.login and self.login['status'] in ('starting', 'pending', 'verifying'):
                if self.login.get('target_account_id')!=target_account_id:raise ValueError('已有其他授权正在进行，请完成或取消后再发起')
                return self.login_public()
            aid = secrets.token_hex(16)
            self.home(aid).mkdir(mode=0o700, parents=True)
            state = {'status': 'starting', 'label': label, 'profile_id': aid, 'expires_at': time.time() + 900}
            if target_account_id:state['target_account_id']=target_account_id
            self.login = state
            async def message(msg):
                if msg.get('method') == 'account/login/completed':
                    self.schedule(self.finish_login(state, (msg.get('params') or {}).get('success') is True))
            async def exited():
                if state['status'] in ('starting', 'pending'):
                    state.update(status='failed', error='授权连接已断开，请重新添加账号')
            rpc = CodexRPC(message, exited, home=self.home(aid)); state['rpc'] = rpc
            try:
                await rpc.start()
                result = await rpc.request('account/login/start', {'type': 'chatgptDeviceCode'}, timeout=45)
                url = result['verificationUrl']; code = result['userCode']
                parsed = urlsplit(url)
                if parsed.scheme != 'https' or parsed.hostname != 'auth.openai.com' or not re.fullmatch(r'[A-Za-z0-9-]{4,30}', code):
                    raise ValueError('授权响应无效')
                state.update(status='pending', verification_url=url, user_code=code, login_id=result['loginId'])
                self.schedule(self.expire_login(state))
                return self.login_public()
            except Exception:
                state.update(status='failed', error='设备码登录暂不可用，请稍后重试，并确认账号支持设备码授权')
                await rpc.stop()
                raise ValueError(state['error'])

    async def finish_login(self, state, success):
        if state.get('target_account_id'):
            async with self.studio.start_lock:
                async with self.lock:
                    return await self.finish_reauthorization(state,success)
        async with self.lock:
            if self.login is not state or state['status'] not in ('starting', 'pending'):
                return
            if not success:
                state.update(status='failed', error='授权未完成或已过期，请重新添加账号')
                await state['rpc'].stop(); return
            state['status'] = 'verifying'
            try:
                raw = (self.home(state['profile_id']) / 'auth.json').read_bytes()
                meta = identity(raw)
                row = {'id': state['profile_id'], 'label': state['label'], 'created': time.time(), 'status': 'unknown', 'checked': None, 'limits': None, **meta}
                self.state['accounts'].append(row); self.save()
                await state['rpc'].stop()
                await self.probe(row['id'])
                state.update(status='completed', account_id=row['id'])
            except Exception:
                state.update(status='failed', error='授权后的验证未通过，请刷新账号状态或重新授权')
                await state['rpc'].stop()
            finally:
                state.pop('user_code', None); state.pop('verification_url', None)

    async def finish_reauthorization(self,state,success):
        if self.login is not state or state['status'] not in ('starting','pending'):return
        rpc=state['rpc'];aid=state['target_account_id']
        if not success:
            state.update(status='failed',error='授权未完成或已过期，请重新授权');await rpc.stop()
            state.pop('user_code',None);state.pop('verification_url',None);return
        state['status']='verifying'
        committed=False
        try:
            row=self.record(aid);staged=self.home(state['profile_id'])/'auth.json'
            raw=staged.read_bytes();meta=identity(raw)
            if meta['identity']!=row.get('identity'):raise ValueError('登录的 ChatGPT 账号或工作空间与原账号不同。原授权和使用者分配未修改，请登录原来的账号重新授权。')
            account=(await rpc.request('account/read',{'refreshToken':False},timeout=25)).get('account')
            if not account or account.get('type')!='chatgpt':raise ValueError('授权验证未通过，请重新授权')
            limits=limits_summary(await rpc.request('account/rateLimits/read',timeout=25))
            raw=staged.read_bytes();meta=identity(raw)
            if meta['identity']!=row.get('identity'):raise ValueError('授权账号标识不一致，原授权已保留')
            await rpc.stop()
            destination=self.home(aid)/'auth.json';old=destination.read_bytes() if destination.exists() else None
            old_row=dict(row);primary=aid==self.state['active'];active_file=self.active_home/'auth.json'
            old_active=active_file.read_bytes() if primary and active_file.exists() else None
            try:
                if primary:
                    self.switching=True;await self.studio.rpc.stop();self.studio.connected=False
                private_write(destination,raw)
                row.update(meta,plan=account.get('planType'),limits=limits,status='exhausted' if limits['exhausted'] else 'ready' if limits['available'] else 'unknown',checked=time.time())
                if primary:
                    private_write(active_file,raw);self.studio.resumed.clear()
                    await self.studio.rpc.start();await self.studio.refresh()
                    if not self.studio.account:raise ValueError('授权运行服务未连接')
                    self.studio.connected=True;self.studio.error=None
                self.save();committed=True
            except Exception:
                if old is not None:private_write(destination,old)
                else:destination.unlink(missing_ok=True)
                row.clear();row.update(old_row)
                if primary:
                    await self.studio.rpc.stop()
                    if old_active is not None:private_write(active_file,old_active)
                    else:active_file.unlink(missing_ok=True)
                    try:
                        await self.studio.rpc.start();await self.studio.refresh();self.studio.connected=bool(self.studio.account)
                    except Exception:self.studio.connected=False
                self.save();raise ValueError('重新授权应用未成功，已恢复原授权；请稍后重试')
            finally:self.switching=False
            state.update(status='completed',account_id=aid)
            if self.on_reauthorized:await self.on_reauthorized(aid)
        except ValueError as exc:state.update(status='failed',error=str(exc))
        except Exception:state.update(status='failed',error='授权后的验证未通过，原授权已保留，请稍后重试')
        finally:
            await rpc.stop();state.pop('user_code',None);state.pop('verification_url',None)
            # Only the disposable authorization candidate is removed.
            staged=self.home(state['profile_id'])/'auth.json';staged.unlink(missing_ok=True)
            if committed and state['status']=='failed':state.update(status='completed',account_id=aid,error='授权已更新，请刷新页面重新连接')

    async def expire_login(self, state):
        await asyncio.sleep(max(0, state['expires_at'] - time.time()))
        if self.login is state and state['status'] == 'pending':
            await self.cancel_login(expired=True)

    async def cancel_login(self, expired=False):
        async with self.lock:
            state = self.login
            if state and state['status'] in ('starting', 'pending'):
                state['status'] = 'expired' if expired else 'cancelled'
                try:
                    await state['rpc'].request('account/login/cancel', {'loginId': state.get('login_id')}, timeout=10)
                except Exception:
                    pass
                await state['rpc'].stop()
                state.pop('user_code', None); state.pop('verification_url', None)
                if state.get('target_account_id'):(self.home(state['profile_id'])/'auth.json').unlink(missing_ok=True)
            return self.login_public()

    async def stop(self):
        await self.cancel_login()
        tasks = list(self.background)
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

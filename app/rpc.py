"""Codex 0.154 JSON-lines client. stdout reader never awaits a request handler."""
import asyncio
import json
import logging
import os

log = logging.getLogger(__name__)


class CodexRPC:
    def __init__(self, on_message, on_exit, home=None):
        self.on_message = on_message
        self.on_exit = on_exit
        self.process = None
        self.pending = {}
        self.counter = 0
        self.lock = asyncio.Lock()
        self.events = asyncio.Queue()
        self.tasks = []
        self.closing = False
        self.home = home
        self.thread_events = {}
        self.dispatchers = {}

    async def start(self):
        env = dict(os.environ)
        for key in list(env):
            if key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL', 'OPENAI_API_BASE', 'CHATGPT_BASE_URL', 'CODEX_THREAD_ID', 'CODEX_PARENT_THREAD_ID') or key.startswith('STUDIO_'):
                env.pop(key, None)
        self.closing = False
        if self.home is not None:
            env['CODEX_HOME'] = str(self.home)
        self.process = await asyncio.create_subprocess_exec(
            os.environ.get('CODEX_BIN', 'codex'), 'app-server', '--listen', 'stdio://',
            '-c', 'forced_login_method="chatgpt"', '-c', 'approval_policy="never"',
            '-c', 'sandbox_mode="workspace-write"',
            '-c', 'cli_auth_credentials_store="file"',
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=env, limit=32*1024*1024)
        self.tasks = [asyncio.create_task(self.read()), asyncio.create_task(self.dispatch()), asyncio.create_task(self.diagnostics())]
        result = await self.request('initialize', {'clientInfo': {'name': 'ai_packaging_studio', 'title': 'AI Packaging Studio', 'version': '0.2.0'},'capabilities':{'experimentalApi':True}})
        await self.send({'method': 'initialized', 'params': {}})
        return result

    async def send(self, message):
        if not self.process or self.process.returncode is not None:
            raise RuntimeError('Codex 连接已断开')
        async with self.lock:
            self.process.stdin.write((json.dumps(message, ensure_ascii=False) + '\n').encode())
            await self.process.stdin.drain()

    async def request(self, method, params=None, timeout=60):
        self.counter += 1
        rid = self.counter
        future = asyncio.get_running_loop().create_future()
        self.pending[rid] = future
        try:
            await self.send({'id': rid, 'method': method, 'params': params or {}})
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError as exc:
            raise RuntimeError(f'Codex {method} 超时') from exc
        finally:
            self.pending.pop(rid, None)

    async def read(self):
        try:
            while line := await self.process.stdout.readline():
                msg = json.loads(line)
                if 'method' in msg:
                    self.events.put_nowait(msg)
                elif msg.get('id') in self.pending:
                    future = self.pending[msg['id']]
                    if not future.done():
                        if 'error' in msg:
                            future.set_exception(RuntimeError(msg['error'].get('message', 'Codex 请求失败')))
                        else:
                            future.set_result(msg.get('result', {}))
        except (ValueError, OSError) as exc:
            log.warning('Codex protocol disconnected: %s', type(exc).__name__)
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(RuntimeError('Codex 连接已断开'))
            if not self.closing:
                await self.on_exit()

    async def dispatch(self):
        while True:
            msg = await self.events.get()
            key = msg.get('params', {}).get('threadId') or ''
            if key not in self.thread_events:
                self.thread_events[key] = asyncio.Queue()
                self.dispatchers[key] = asyncio.create_task(self.dispatch_thread(key))
            self.thread_events[key].put_nowait(msg)

    async def dispatch_thread(self, key):
        # Preserve order within a conversation while slow export tools in one
        # project leave every other project's streaming messages responsive.
        while True:
            msg = await self.thread_events[key].get()
            try:
                await self.on_message(msg)
            except Exception:
                log.exception('Codex event handling failed')

    async def diagnostics(self):
        while await self.process.stderr.readline():
            pass  # Never forward logs which could include paths or account details.

    async def stop(self):
        self.closing = True
        if self.process and self.process.returncode is None:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), 5)
            except asyncio.TimeoutError:
                self.process.kill()
                await self.process.wait()
        tasks = self.tasks + list(self.dispatchers.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
        self.dispatchers.clear()
        self.thread_events.clear()
        self.events = asyncio.Queue()

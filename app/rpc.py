"""JSON-lines client with bounded chunk framing for image-heavy thread history."""
import asyncio
import json
import logging
import os

log = logging.getLogger(__name__)

# Projects share an authenticated runtime, never cross-thread model memories.
PROJECT_CONTEXT_CONFIG = {'memories.generate_memories': False, 'memories.use_memories': False}
MAX_FRAME_BYTES = 256 * 1024 * 1024


class FrameTooLarge(ValueError):
    pass


async def json_lines(stream, max_bytes=MAX_FRAME_BYTES):
    # readline() inherits StreamReader's limit. A resumed thread can exceed it
    # because the runtime includes inline images in its JSON response.
    buffer = bytearray()
    scanned = 0
    while chunk := await stream.read(1024 * 1024):
        buffer.extend(chunk)
        start = 0
        while (end := buffer.find(b'\n', scanned)) >= 0:
            if end - start > max_bytes:
                raise FrameTooLarge('Protocol frame exceeds configured bound')
            frame = buffer[start:end]
            start = scanned = end + 1
            if frame.strip():
                yield json.loads(frame)
        if start:
            del buffer[:start]
        scanned = len(buffer)
        if len(buffer) > max_bytes:
            raise FrameTooLarge('Protocol frame exceeds configured bound')
    if buffer.strip():
        yield json.loads(buffer)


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
            *[arg for key in PROJECT_CONTEXT_CONFIG for arg in ('-c', key+'=false')],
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
            async for msg in json_lines(self.process.stdout):
                if not isinstance(msg, dict):
                    raise ValueError('Invalid protocol envelope')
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
            # Type distinguishes frame size, invalid JSON and I/O without
            # logging image data, message contents or credentials.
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
        while await self.process.stderr.read(65536):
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

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from app.rpc import CodexRPC, FrameTooLarge, json_lines

class Chunks:
    def __init__(self, chunks):self.chunks=iter(chunks)
    async def read(self, size):return next(self.chunks,b'')

class FrameTests(unittest.IsolatedAsyncioTestCase):
    async def test_large_resume_response_resolves_and_next_event_survives(self):
        # Reproduce a >32 MiB image history followed by an ordinary event.
        size=33*1024*1024
        pieces=[b'{"id":1,"result":{"image":"']+[b'x'*1024*1024]*33+[b'"}}\n{"method":"turn/completed","params":{}}\n']
        rpc=CodexRPC(AsyncMock(),AsyncMock());rpc.closing=True
        rpc.process=SimpleNamespace(stdout=Chunks(pieces))
        future=asyncio.get_running_loop().create_future();rpc.pending[1]=future
        await rpc.read()
        self.assertEqual(len(future.result()['image']),size)
        self.assertEqual(rpc.events.get_nowait()['method'],'turn/completed')
        rpc.on_exit.assert_not_awaited()

    async def test_utf8_split_many_frames_blank_lines_and_final_no_newline(self):
        data='{"text":"包装"}\n\n{"id":2}\r\n{"id":3}'.encode()
        self.assertEqual([m async for m in json_lines(Chunks([bytes([b]) for b in data]))],[{'text':'包装'},{'id':2},{'id':3}])

    async def test_bound_is_per_frame_not_per_chunk(self):
        self.assertEqual(len([m async for m in json_lines(Chunks([b'{"id":1}\n'*100]),max_bytes=8)]),100)
        for chunks in [[b'x'*10],[b'x'*10+b'\n'],[b'{}\n'+b'x'*10]]:
            with self.subTest(chunks=chunks),self.assertRaises(FrameTooLarge):
                [m async for m in json_lines(Chunks(chunks),max_bytes=8)]

    async def test_invalid_json_fails_pending_and_marks_disconnect_without_content_logging(self):
        rpc=CodexRPC(AsyncMock(),AsyncMock());rpc.process=SimpleNamespace(stdout=Chunks([b'{SECRET-not-json}\n']))
        future=asyncio.get_running_loop().create_future();rpc.pending[1]=future
        with self.assertLogs('app.rpc',level='WARNING') as logs:await rpc.read()
        with self.assertRaises(RuntimeError):future.result()
        rpc.on_exit.assert_awaited_once()
        self.assertNotIn('SECRET',''.join(logs.output))
        self.assertIn('JSONDecodeError',''.join(logs.output))

    async def test_stderr_drains_long_non_line_diagnostics(self):
        rpc=CodexRPC(AsyncMock(),AsyncMock());rpc.process=SimpleNamespace(stderr=Chunks([b'x'*65536]*20))
        await rpc.diagnostics()

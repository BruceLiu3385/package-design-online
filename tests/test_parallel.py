import asyncio,json,unittest
from unittest.mock import AsyncMock
import test_studio
from app import store as s
from app.rpc import CodexRPC


class ParallelTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_studio.ProtocolTests.asyncSetUp

    async def second_project(self):
        pid=s.uid();s.execute('INSERT INTO projects VALUES (?,?,?,?,?,?)',(pid,'owner','parallel B',None,1,1))
        for folder in ('source','design','preview','output','history','profiles'):s.path(pid,folder).mkdir(parents=True)
        s.atomic_json(s.path(pid,'project.json'),test_studio.SPEC)
        async def request(method,params=None,**kwargs):
            if method=='account/rateLimits/read':return {}
            if method=='thread/start':return {'thread':{'id':'thread-'+params['cwd'].split('/')[-1].split('\\')[-1]}}
            if method=='turn/start':return {'turn':{'id':'turn-'+params['threadId'],'status':'inProgress'}}
        self.studio.rpc.request=AsyncMock(side_effect=request)
        return pid

    async def test_two_projects_run_independently_same_project_stays_serial(self):
        second=await self.second_project()
        a,b=await asyncio.gather(self.studio.send(self.pid,'A','gpt-6-astra','medium',[]),self.studio.send(second,'B','gpt-6-astra','medium',[]))
        self.assertEqual(len(self.studio.active),2);self.assertNotEqual(a['thread_id'],b['thread_id'])
        with self.assertRaises(ValueError):await self.studio.send(self.pid,'duplicate','gpt-6-astra','medium',[])
        await self.studio.on_message({'method':'item/agentMessage/delta','params':{'threadId':a['thread_id'],'itemId':'same-id','delta':'A reply'}})
        await self.studio.on_message({'method':'item/agentMessage/delta','params':{'threadId':b['thread_id'],'itemId':'same-id','delta':'B reply'}})
        self.assertEqual(self.studio.snapshot(self.pid)['messages'][-1]['text'],'A reply')
        self.assertEqual(self.studio.snapshot(second)['messages'][-1]['text'],'B reply')
        await self.studio.on_message({'method':'turn/completed','params':{'threadId':a['thread_id'],'turn':{'id':a['turn_id'],'status':'completed'}}})
        self.assertNotIn(self.pid,self.studio.active);self.assertIn(second,self.studio.active)
        await self.studio.interrupt(second)
        self.assertEqual(self.studio.rpc.request.call_args.args[1]['threadId'],b['thread_id'])

    async def test_export_lock_is_project_scoped_but_account_control_is_global(self):
        second=await self.second_project()
        async with self.studio.project_lock(self.pid):
            self.assertTrue(self.studio.operations_busy())
            with self.assertRaises(ValueError):await self.studio.send(self.pid,'A','gpt-6-astra','medium',[])
            await self.studio.send(second,'B','gpt-6-astra','medium',[])
            with self.assertRaises(ValueError):await self.studio.reconnect()

    async def test_slow_tool_does_not_block_other_thread_and_preserves_order(self):
        gate=asyncio.Event();started=asyncio.Event();other=asyncio.Event();seen=[]
        async def handler(msg):
            if msg['n']==1:started.set();await gate.wait()
            seen.append(msg['n'])
            if msg['n']==3:other.set()
        rpc=CodexRPC(handler,AsyncMock());rpc.tasks=[asyncio.create_task(rpc.dispatch())]
        try:
            for n,thread in ((1,'A'),(2,'A'),(3,'B')):rpc.events.put_nowait({'params':{'threadId':thread},'n':n})
            await asyncio.wait_for(started.wait(),1);await asyncio.wait_for(other.wait(),1)
            self.assertEqual(seen,[3]);gate.set()
            for _ in range(20):
                if len(seen)==3:break
                await asyncio.sleep(.01)
            self.assertEqual(seen,[3,1,2])
        finally:await rpc.stop()

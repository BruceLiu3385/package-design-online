"""Validate runtime protocol support without generating a model turn."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.rpc import CodexRPC
from app import packaging

async def noop(*args):pass
async def main():
    rpc=CodexRPC(noop,noop)
    thread=None
    try:
        await rpc.start()
        catalog=await rpc.request('model/list',{'includeHidden':False})
        assert any(m.get('model')=='gpt-6-astra' for m in catalog['data'])
        with tempfile.TemporaryDirectory(prefix='protocol-v02-',dir='/var/lib/ai-packaging-studio') as root:
            config={'cwd':root,'model':'gpt-6-astra','sandbox':'workspace-write','approvalPolicy':'never','developerInstructions':packaging.INSTRUCTIONS}
            # A legacy thread gains tools during resume; the existing project conversation is retained.
            result=await rpc.request('thread/start',{**config,'dynamicTools':packaging.TOOLS})
            thread=result['thread']['id']
            await rpc.request('thread/inject_items',{'threadId':thread,'items':[{'type':'message','role':'user','content':[{'type':'input_text','text':'Local protocol validation. No model work requested.'}]}]})
            resumed=await rpc.request('thread/resume',{'threadId':thread,**config,'dynamicTools':packaging.TOOLS})
            assert resumed['thread']['id']==thread
            assert packaging.SKILL.is_file()
            limits=await rpc.request('account/rateLimits/read')
            print(json.dumps({'runtime_start_and_resume':True,'skill_file':True,'tool_count':len(packaging.TOOLS),'quota_allowed':limits.get('ordinaryUsageAllowed'),'model_turns':0}))
    finally:
        if thread:
            try:await rpc.request('thread/archive',{'threadId':thread})
            except RuntimeError:pass
        await rpc.stop()

asyncio.run(main())

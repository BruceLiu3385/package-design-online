"""Read-only identity/limit discovery for existing server auth homes; no model turns."""
import json
import os
import subprocess
from pathlib import Path

base=Path('/home/packaging/.codex')
homes=[base]
accounts=base/'accounts'
if accounts.is_dir():
    homes += [p for p in accounts.iterdir() if p.is_dir() and (p/'auth.json').exists()]
seen=set()
for home in homes:
    real=home.resolve()
    if real in seen or not (real/'auth.json').exists():continue
    seen.add(real)
    proc=subprocess.Popen(['/home/packaging/.local/bin/codex','app-server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,env={**os.environ,'CODEX_HOME':str(real)})
    try:
        def request(rid,method,params):
            proc.stdin.write(json.dumps({'id':rid,'method':method,'params':params})+'\n');proc.stdin.flush()
            for line in proc.stdout:
                msg=json.loads(line)
                if msg.get('id')==rid:return msg.get('result',{'error':msg.get('error',{}).get('message')})
        request(1,'initialize',{'clientInfo':{'name':'packaging_account_check','version':'0.1'}})
        proc.stdin.write('{"method":"initialized"}\n');proc.stdin.flush()
        account=request(2,'account/read',{'refreshToken':False}).get('account')
        limits=request(3,'account/rateLimits/read',{})
        print(json.dumps({'home':str(real),'account_type':account.get('type') if account else None,'plan':account.get('planType') if account else None,'limits':limits},ensure_ascii=False),flush=True)
    finally:
        proc.terminate()
        try:proc.wait(timeout=3)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()

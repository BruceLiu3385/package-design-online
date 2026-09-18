"""Read-only check of existing delivery manifests; no model or project changes."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import delivery,store as s
pid='eb2053c2-5fa6-4fd7-979a-06db95d04443'
result=delivery.catalog(pid)
print(json.dumps({'bundles':result['bundles'],'version_count':len(result['versions'])},ensure_ascii=False))
assert len(result['bundles'])==3
assert result['bundles'][0]['name']=='BASTOUR-gold-5sets-v3-20260918.zip'
assert result['bundles'][0]['ready']==10 and result['bundles'][0]['total']==10

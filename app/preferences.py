"""Display names never replace protocol model/effort identifiers."""
import json
from . import store as s
from .model_catalog import select_model, visible_models

TIERS = [('gpt-5.2','青铜'),('gpt-5.5','白银'),('gpt-5.6-luna','黄金'),('gpt-5.6-terra','铂金'),('gpt-5.6-sol','钻石'),('gpt-6-astra','星耀')]
EFFORTS = {'low':'快速思考','medium':'标准思考','high':'深入思考','xhigh':'更深入','max':'最高深度'}

def read(user_id, models=()):
    row=s.query('SELECT value FROM preferences WHERE user_id=?',(user_id,),one=True)
    saved=json.loads(row['value']) if row else {}
    model = select_model(models, saved.get('model')) or saved.get('model', '')
    return {'effort':'high','model_labels':{},'effort_labels':{},**saved,'model':model}

def save(user_id,value,models):
    if not isinstance(value,dict) or set(value)-{'model','effort','model_labels','effort_labels'}:
        raise ValueError('无效设置')
    available={m['model'] for m in visible_models(models)}
    known=available|{m for m,_ in TIERS}
    previous=read(user_id,models)
    for key in ('model_labels','effort_labels'):
        labels=value.get(key,previous[key])
        allowed=known if key=='model_labels' else set(EFFORTS)
        if not isinstance(labels,dict) or len(labels)>100:
            raise ValueError('显示名称设置无效')
        if any(k not in allowed or not isinstance(v,str) or len(v.strip())>32 or any(ord(c)<32 for c in v) for k,v in labels.items()):
            raise ValueError('显示名称应为 1–32 个字符，且对应有效选项')
        previous[key]={k:v.strip() for k,v in labels.items() if v.strip()}
    if 'model' in value:
        if value['model'] not in available:raise ValueError('模型不可用')
        previous['model']=value['model']
    if 'effort' in value:
        if value['effort'] not in EFFORTS:raise ValueError('不支持此思考强度')
        previous['effort']=value['effort']
    s.execute('INSERT INTO preferences VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET value=excluded.value',(user_id,json.dumps(previous,ensure_ascii=False)))
    return previous

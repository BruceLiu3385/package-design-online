"""Display names never replace protocol model/effort identifiers."""
import json
from . import store as s
from .model_catalog import select_model, visible_models

EFFORTS = {'low':'快速思考','medium':'标准思考','high':'深入思考','xhigh':'更深入','max':'最高深度'}

def read(user_id, models=()):
    row=s.query('SELECT value FROM preferences WHERE user_id=?',(user_id,),one=True)
    saved=json.loads(row['value']) if row else {}
    # Keep the old response key for older clients, but retire stored aliases.
    model = select_model(models, saved.get('model')) or saved.get('model', '')
    return {'effort':'high','effort_labels':{},**saved,'model_labels':{},'model':model}

def save(user_id,value,models):
    if not isinstance(value,dict) or set(value)-{'model','effort','model_labels','effort_labels'}:
        raise ValueError('无效设置')
    known={m['model']:m for m in visible_models(models)}
    previous=read(user_id,models)
    for key in ('effort_labels',):
        labels=value.get(key,previous[key])
        allowed=set(EFFORTS)
        if not isinstance(labels,dict) or len(labels)>100:
            raise ValueError('显示名称设置无效')
        if any(k not in allowed or not isinstance(v,str) or len(v.strip())>32 or any(ord(c)<32 for c in v) for k,v in labels.items()):
            raise ValueError('显示名称应为 1–32 个字符，且对应有效选项')
        previous[key]={k:v.strip() for k,v in labels.items() if v.strip()}
    if 'model' in value:
        if value['model'] not in known:raise ValueError('模型不可用')
        previous['model']=value['model']
    if 'effort' in value:
        if value['effort'] not in EFFORTS:raise ValueError('不支持此思考强度')
        previous['effort']=value['effort']
    if 'model' in value or 'effort' in value:
        info=known.get(previous['model'])
        if not info:raise ValueError('当前账号没有返回该模型，请刷新模型列表并重新选择')
        allowed={e['reasoningEffort'] for e in info.get('supportedReasoningEfforts',[{'reasoningEffort':e} for e in ('medium','high','xhigh')])} & set(EFFORTS)
        if previous['effort'] not in allowed:raise ValueError('当前模型不支持所选思考深度')
    s.execute('INSERT INTO preferences VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET value=excluded.value',(user_id,json.dumps(previous,ensure_ascii=False)))
    return previous

export const effortNames={low:'快速思考',medium:'标准思考',high:'深入思考',xhigh:'更深入',max:'最高深度'}
export function modelsWithNames(models){
 const seen=new Set()
 return models.flatMap(m=>{
  const key=m.model||m.id
  if(typeof key!=='string'||!key||m.hidden||seen.has(key))return []
  seen.add(key)
  return [{...m,key,label:key,available:true}]
 })
}
export function supportedEfforts(model){return model?(model.supportedReasoningEfforts||['medium','high','xhigh'].map(reasoningEffort=>({reasoningEffort}))).map(e=>e.reasoningEffort).filter(e=>Object.hasOwn(effortNames,e)):[]}
export function isCapacityError(text){return /Selected model is at capacity\b|\bserver_is_overloaded\b/i.test(String(text??''))}
export function eventText(message){
 if(message.status==='recovered')return '先前的临时错误已恢复，本轮对话已结束。'
 if(isCapacityError(message.text))return message.status==='running'
  ?'所选模型服务暂时繁忙，基础服务正在自动重试，请稍候。'
  :'所选模型服务暂时繁忙，本次请求未完成。可稍后继续，或切换其他模型后继续。这表示模型服务容量不足，不代表账号额度已用尽。'
 return serviceText(message.text)
}
// Display-only error text; never rewrite model identifiers, URLs, files or user/AI content.
export function serviceText(value){return String(value??'').replace(/\bchatgpt\b/gi,'基础服务').replace(/(?<![\w-])codex\b/gi,'模型服务').replace(/\bopenai\b/gi,'基础服务提供方')}

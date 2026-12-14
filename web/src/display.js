export const tiers=[['gpt-5.2','青铜'],['gpt-5.5','白银'],['gpt-5.6-luna','黄金'],['gpt-5.6-terra','铂金'],['gpt-5.6-sol','钻石'],['gpt-6-astra','星耀'],['gpt-6.3-astra','GPT-6.3 Astra']]
export const effortNames={low:'快速思考',medium:'标准思考',high:'深入思考',xhigh:'更深入',max:'最高深度'}
export function modelsWithNames(models,selected,labels={}){
 const entries=[...new Map(models.map(m=>[m.model||m.id,{...m,key:m.model||m.id,available:true}])).values()]
 if(selected&&!entries.some(m=>m.key===selected))entries.push({key:selected,available:false})
 const rank=id=>{const i=tiers.findIndex(t=>t[0]===id);return i<0?tiers.length:i}
 entries.sort((a,b)=>rank(a.key)-rank(b.key)||a.key.localeCompare(b.key))
 let extra=0
 return entries.map(m=>{const defaultName=tiers.find(t=>t[0]===m.key)?.[1]||`扩展模型 ${++extra}`;return {...m,defaultName,label:labels[m.key]||defaultName}})
}
export function supportedEfforts(model){return (model?.supportedReasoningEfforts||['medium','high','xhigh'].map(reasoningEffort=>({reasoningEffort}))).map(e=>e.reasoningEffort).filter(e=>Object.hasOwn(effortNames,e))}
// Display-only error text; never rewrite model identifiers, URLs, files or user/AI content.
export function serviceText(value){return String(value??'').replace(/\bgpt[-\s]?\d+(?:\.\d+)?(?:[-\s]+(?:astra|sol|terra|luna|codex))?\b/gi,'基础模型').replace(/\bchatgpt\b/gi,'基础服务').replace(/\bcodex\b/gi,'模型服务').replace(/\bopenai\b/gi,'基础服务提供方')}

import test from 'node:test'
import assert from 'node:assert/strict'
import {modelsWithNames,supportedEfforts,serviceText} from './display.js'
test('GPT-6.3 Astra has a recognizable name and the exact runtime ID',()=>{
 const [astra]=modelsWithNames([{model:'gpt-6.3-astra'}],'gpt-6.3-astra')
 assert.equal(astra.label,'GPT-6.3 Astra')
 assert.equal(astra.key,'gpt-6.3-astra')
 assert.deepEqual(modelsWithNames([],''),[])
})
test('desktop tiers stay stable and labels do not rewrite model ids',()=>{
 const names=modelsWithNames([{model:'gpt-6-astra'},{model:'gpt-5.2'},{model:'new-service-model'}],'gpt-6-astra',{'gpt-6-astra':'首席设计'})
 assert.equal(names[0].label,'青铜');assert.equal(names[1].label,'首席设计');assert.equal(names[1].key,'gpt-6-astra');assert.equal(names[2].label,'扩展模型 1')
 assert.equal(modelsWithNames([], 'gpt-6-astra')[0].available,false)
})
test('effort labels use only supported desktop policy and errors hide provider ids',()=>{
 assert.deepEqual(supportedEfforts({supportedReasoningEfforts:[{reasoningEffort:'high'},{reasoningEffort:'ultra'}]}),['high'])
 assert.equal(serviceText('Codex: GPT-6 Astra via ChatGPT'), '模型服务: 基础模型 via 基础服务')
})

import test from 'node:test'
import assert from 'node:assert/strict'
import {modelsWithNames,supportedEfforts,serviceText} from './display.js'
test('only runtime models appear, in runtime order, ignoring legacy aliases',()=>{
 const names=modelsWithNames([{model:'gpt-6-astra'},{model:'gpt-5.2'},{model:'new-service-model'}],'gpt-6-astra',{'gpt-6-astra':'首席设计'})
 assert.deepEqual(names.map(m=>m.label),['gpt-6-astra','gpt-5.2','new-service-model'])
 assert.deepEqual(modelsWithNames([], 'gpt-6-astra'),[])
 assert.deepEqual(modelsWithNames([{model:'hidden',hidden:true},{id:'actual'},{model:'actual'},{}]).map(m=>m.key),['actual'])
})
test('Ultra stays disabled and error messages preserve actual model names',()=>{
 assert.deepEqual(supportedEfforts({supportedReasoningEfforts:[{reasoningEffort:'high'},{reasoningEffort:'ultra'}]}),['high'])
 assert.equal(serviceText('Codex: GPT-6 Astra via ChatGPT'), '模型服务: GPT-6 Astra via 基础服务')
 assert.equal(serviceText('gpt-5.3-codex gpt-image-2.5-sunburst'),'gpt-5.3-codex gpt-image-2.5-sunburst')
 assert.deepEqual(supportedEfforts(),[])
})

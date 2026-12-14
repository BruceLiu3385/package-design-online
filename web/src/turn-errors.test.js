import {test} from 'node:test'
import assert from 'node:assert/strict'
import {conversationMessages} from './workspace.js'
import {eventText,isCapacityError} from './display.js'

const text='Selected model is at capacity. Please try a different model.'
const error={id:'old-1',role:'event',status:'failed',text,created:100,detail:''}
test('legacy duplicate notifications collapse without changing stored messages',()=>{
 const rows=[error,{...error,id:'old-2',created:100.1}]
 assert.deepEqual(conversationMessages(rows),[error])
 assert.equal(rows.length,2)
})
test('different turns, later errors, and errors separated by user input stay visible',()=>{
 for(const next of [{...error,created:103},{...error,detail:'{"turn_id":"new-turn"}'},{...error,text:'Different error'}]){
  assert.equal(conversationMessages([error,next]).length,2)
 }
 assert.equal(conversationMessages([error,{role:'user',text:'continue'},error]).length,3)
})
test('capacity errors explain availability without inventing exhausted quota',()=>{
 assert.equal(isCapacityError(text),true)
 assert.match(eventText(error),/服务暂时繁忙/)
 assert.match(eventText(error),/不代表账号额度已用尽/)
 assert.doesNotMatch(eventText(error),/Selected model/)
 assert.equal(isCapacityError('Usage limit reached'),false)
 assert.equal(eventText({...error,text:'Usage limit reached'}),'Usage limit reached')
})
test('retry and recovery states are not described as terminal failures',()=>{
 assert.match(eventText({...error,status:'running'}),/正在自动重试/)
 assert.doesNotMatch(eventText({...error,status:'running'}),/请求未完成/)
 assert.match(eventText({...error,status:'recovered'}),/已恢复/)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import {formatTimestamp,timestampISO,quotaBucket,quotaWindows} from './conversation-meta.js'

test('stored Unix seconds display date and seconds in Beijing time, including midnight',()=>{
 const created=Date.parse('2026-09-20T16:00:09.999Z')/1000
 assert.equal(formatTimestamp(created),'2026-09-21 00:00:09')
 assert.equal(timestampISO(created),'2026-09-20T16:00:09.999Z')
 for(const value of [null,undefined,'1780000000',NaN,Infinity,-1,0,1e20]){
  assert.equal(formatTimestamp(value),'时间未记录')
  assert.equal(timestampISO(value),null)
 }
})
test('quota uses the selected model bucket instead of an unrelated legacy view',()=>{
 const normal={primary:{usedPercent:23,windowDurationMins:300}}
 const spark={primary:{usedPercent:80,windowDurationMins:60}}
 const result={rateLimits:spark,rateLimitsByLimitId:{codex:normal,codex_bengalfox:spark}}
 assert.equal(quotaWindows(result,'gpt-6-astra')[0].remaining,77)
 assert.equal(quotaWindows(result,'gpt-5.3-codex-spark')[0].remaining,20)
 assert.equal(quotaBucket({...result,rateLimitsByLimitId:{codex:normal}},'spark'),null)
 assert.equal(quotaBucket({rateLimits:{...spark,limitId:'codex_bengalfox'}},'gpt-6-astra'),null)
})
test('zero usage means 100 percent remaining; missing values are unknown',()=>{
 const windows=quotaWindows({rateLimits:{primary:{usedPercent:0,windowDurationMins:300},secondary:{usedPercent:null,windowDurationMins:10080}}},'gpt-6-astra')
 assert.deepEqual(windows.map(w=>[w.label,w.percent]),[['5 小时额度','100%'],['每周额度','暂无数据']])
 assert.equal(windows[1].remaining,null)
 assert.equal(windows[1].resetsAt,null)
 assert.deepEqual(quotaWindows(null,'gpt-6-astra'),[])
 assert.deepEqual(quotaWindows({rateLimits:{primary:null,secondary:null}},'gpt-6-astra'),[])
})
test('quota clamps out-of-range usage and preserves precise reset timestamps',()=>{
 const w=usedPercent=>quotaWindows({rateLimits:{primary:{usedPercent,windowDurationMins:15,resetsAt:1790000001}}},'gpt-6-astra')[0]
 assert.equal(w(150).percent,'0%');assert.equal(w(-5).percent,'100%')
 assert.equal(w(65.75).percent,'34.3%');assert.equal(w(65.75).label,'15 分钟额度')
 assert.equal(w(20).resetsAt,1790000001)
 for(const value of [NaN,Infinity,'20',null,undefined])assert.equal(w(value).percent,'暂无数据')
})

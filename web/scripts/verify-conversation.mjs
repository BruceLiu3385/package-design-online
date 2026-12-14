// Uses local fixtures only: no production login, model call, or project mutation.
import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
import {mkdir} from 'node:fs/promises'

const url = process.env.STUDIO_PREVIEW_URL || 'http://127.0.0.1:5179'
const browser = await chromium.launch({channel:process.env.TEST_BROWSER || 'msedge',headless:true})
const context = await browser.newContext({viewport:{width:1920,height:1080},timezoneId:'America/Los_Angeles'})
const page = await context.newPage()
const errors=[];page.on('pageerror',e=>errors.push(e.message))
const created=Date.parse('2026-09-21T01:14:08Z')/1000
const project={id:'qa-project',title:'精华液包装设计 · 显示验证',updated:created,title_revision:1}
const messages=[{id:'question-1',role:'user',text:'请保留产品文字和原始尺寸，创作十套不同风格的包装。',created,status:'completed'},
 {id:'reply-1',role:'assistant',text:'已核对产品文案和尺寸。可以继续补充主图、颜色和局部排版的要求。',created:created+2,status:'completed'},
 {id:'question-2',role:'user',text:'根据我最新提供的设计文件作为参考，生成 A 套外盒最终可生产版本的正式刀模文件。',created:created+65,status:'completed'}]
let limits={rateLimitsByLimitId:{codex:{primary:{usedPercent:23,windowDurationMins:300,resetsAt:created+3600},secondary:{usedPercent:86,windowDurationMins:10080,resetsAt:created+604800}}}}
let failRefresh=false,refreshes=0
await page.route('**/api/**',async route=>{
 const path=new URL(route.request().url()).pathname
 let value
 if(path==='/api/me')value={id:'qa-user',username:'设计师'}
 else if(path==='/api/projects')value=[project]
 else if(path==='/api/projects/qa-project')value={project,messages,files:[],active:null,delivery:{bundles:[],versions:[]},pending:[]}
 else if(path==='/api/preferences')value={model:'gpt-6-astra',effort:'high',model_labels:{},effort_labels:{}}
 else if(path==='/api/status'){
  if(new URL(route.request().url()).searchParams.has('refresh_limits')){refreshes++;if(failRefresh)return route.fulfill({status:503,json:{detail:'fixture unavailable'}})}
  value={connected:true,account:{logged_in:true},limits,limits_refreshed:created+80,models:[{model:'gpt-6-astra'}]}
 }else return route.fulfill({status:404,json:{detail:'Unknown test route'}})
 return route.fulfill({json:value})
})
let liveSocket
await page.routeWebSocket('**/api/projects/*/events',ws=>{liveSocket=ws})
await mkdir('../outputs',{recursive:true})
try{
 await page.goto(url)
 const quota=page.getByRole('region',{name:'基础服务剩余额度'})
 await quota.waitFor()
 assert.equal(await page.locator('.message-time').count(),2)
 assert.match(await page.locator('.message-time').first().textContent(),/2026-09-21 09:14:08/)
 assert.match(await page.locator('.message-time').nth(1).textContent(),/2026-09-21 09:15:13/)
 assert.equal(await page.locator('.message-time').first().getAttribute('datetime'),'2026-09-21T01:14:08.000Z')
 assert.match(await quota.textContent(),/77%/);assert.match(await quota.textContent(),/14%/)
 assert.match(await quota.textContent(),/2026-09-21 10:14:08 重置/)
 await page.screenshot({path:'../outputs/conversation-desktop.png',fullPage:true})
 await page.reload();await quota.waitFor()
 assert.match(await page.locator('.message-time').first().textContent(),/2026-09-21 09:14:08/)
 liveSocket.send(JSON.stringify({type:'messages',messages:[...messages,{id:'follow-up',role:'user',text:'再调整字体。',created:created+120,status:'completed'}]}))
 await page.getByText('再调整字体。',{exact:true}).waitFor()
 assert.match(await page.locator('.message-time').last().textContent(),/2026-09-21 09:16:08/)
 const failure={id:'failure-1',role:'event',status:'failed',text:'Selected model is at capacity. Please try a different model.',created:created+130,detail:''}
 liveSocket.send(JSON.stringify({type:'messages',messages:[...messages,failure,{...failure,id:'failure-2',created:created+130.1}]}))
 const continueButton=page.getByRole('button',{name:'填入继续要求',exact:true})
 await continueButton.waitFor()
 assert.equal(await page.locator('.chat-message.event').count(),1)
 assert.match(await page.locator('.chat-message.event').textContent(),/不代表账号额度已用尽/)
 assert.match(await page.locator('.chat-message.event .message-time').textContent(),/2026-09-21 09:16:18/)
 const composer=page.getByRole('textbox',{name:'设计对话'})
 await composer.fill('我还在编辑的要求')
 assert.equal(await continueButton.isDisabled(),true)
 await composer.fill('');await continueButton.click()
 assert.match(await composer.inputValue(),/先检查现有文件/)
 await page.screenshot({path:'../outputs/capacity-desktop.png',fullPage:true})
 await composer.fill('')
 liveSocket.send(JSON.stringify({type:'messages',messages:[...messages,{...failure,status:'running',detail:'retry'}]}))
 await page.getByText('所选模型服务暂时繁忙，基础服务正在自动重试，请稍候。',{exact:true}).waitFor()
 assert.equal(await continueButton.count(),0)
 liveSocket.send(JSON.stringify({type:'messages',messages:[...messages,{...failure,status:'recovered',detail:'retry'}]}))
 await page.getByText('先前的临时错误已恢复，本轮对话已结束。',{exact:true}).waitFor()
 assert.equal(await continueButton.count(),0)
 liveSocket.send(JSON.stringify({type:'messages',messages:[...messages,failure,{id:'later-question',role:'user',text:'继续完成设计',created:created+200,status:'completed'}]}))
 await page.getByText('继续完成设计',{exact:true}).waitFor()
 assert.equal(await continueButton.count(),0,'Historical failures do not offer a stale continuation action')
 limits={rateLimits:{primary:{usedPercent:0,windowDurationMins:300,resetsAt:created+3600},secondary:{usedPercent:null,windowDurationMins:10080}}}
 await quota.getByRole('button',{name:'刷新剩余额度'}).click()
 await quota.getByText('100%',{exact:true}).waitFor()
 assert.equal(refreshes,1);assert.match(await quota.textContent(),/暂无数据/)
 failRefresh=true
 await quota.getByRole('button',{name:'刷新剩余额度'}).click()
 await quota.getByText('刷新失败，显示上次数据，请重试',{exact:true}).waitFor()
 assert.match(await quota.textContent(),/100%/)
 failRefresh=false;limits=null
 await quota.getByRole('button',{name:'刷新剩余额度'}).click()
 await quota.getByText('暂无额度数据',{exact:true}).waitFor()
 assert.equal(await quota.getByRole('progressbar').count(),0)
 limits={rateLimits:{primary:{usedPercent:23,windowDurationMins:300,resetsAt:created+3600},secondary:{usedPercent:86,windowDurationMins:10080,resetsAt:created+604800}}}
 await page.setViewportSize({width:390,height:844});await page.reload();await page.getByRole('textbox',{name:'设计对话'}).waitFor()
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'No horizontal page overflow')
 const input=await page.getByRole('textbox',{name:'设计对话'}).boundingBox()
 assert.ok(input.y>=0&&input.y+input.height<=844,'Composer stays visible on mobile')
 assert.equal(await page.locator('.message-time').count(),2)
 await page.screenshot({path:'../outputs/conversation-mobile.png',fullPage:true})
 await page.getByRole('button',{name:'显示或隐藏项目',exact:true}).click()
 await quota.waitFor()
 await page.screenshot({path:'../outputs/conversation-mobile-sidebar.png',fullPage:true})
 assert.deepEqual(errors,[])
 console.log('PASS: timestamps, quota, capacity deduplication and translation, continuation draft, retry/recovery, historical errors, desktop/mobile layout')
}finally{await browser.close()}

// Fixtures exercise real UI events and request payloads without consuming quota.
import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
import {mkdir} from 'node:fs/promises'
const browser=await chromium.launch({channel:process.env.TEST_BROWSER||'msedge',headless:true})
const page=await browser.newPage({viewport:{width:1440,height:1000}})
const efforts=(...values)=>values.map(reasoningEffort=>({reasoningEffort}))
let models=[{model:'gpt-6-astra',isDefault:true,supportedReasoningEfforts:efforts('high','max','ultra')},{model:'gpt-5.6-sol',defaultReasoningEffort:'medium',supportedReasoningEfforts:efforts('low','medium')},{model:'hidden',hidden:true}]
let prefs={model:'gpt-6-astra',effort:'high',model_labels:{'gpt-6-astra':'星耀','gpt-5.6-sol':'钻石'},effort_labels:{}}
let turns=[],writes=[],refreshes=0
const errors=[];page.on('pageerror',e=>errors.push(e.message))
const project={id:'test',title:'模型验证',updated:1}
await page.route('**/api/**',async route=>{
 const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();let value
 if(path==='/api/me')value={id:'qa',username:'验证'}
 else if(path==='/api/status'){
  if(url.searchParams.has('refresh_models'))refreshes++
  value={connected:true,account:{logged_in:true},models,models_refreshed:1790640000,limits:null}
 }else if(path==='/api/preferences'){
  if(method==='PUT'){const data=route.request().postDataJSON();writes.push(data);prefs={...prefs,...data}}
  value=prefs
 }else if(path==='/api/projects')value=[project]
 else if(path==='/api/projects/test')value={project,messages:[],files:[],active:null,pending:[],delivery:{bundles:[],versions:[]}}
 else if(path==='/api/projects/test/turn'){turns.push(route.request().postDataJSON());value={turn_id:null}}
 else if(path==='/api/chatgpt/accounts')value={accounts:[],login:{},can_manage:false}
 else if(path==='/api/converters')value={devices:[]}
 else return route.fulfill({status:404,json:{detail:'Unknown fixture'}})
 return route.fulfill({json:value})
})
await page.routeWebSocket('**/api/projects/*/events',()=>{})
const until=async fn=>{for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,30))}throw new Error('timed out')}
try{
 await page.goto(process.env.STUDIO_PREVIEW_URL||'http://127.0.0.1:5179')
 const select=page.getByLabel('设计模型'),effort=page.getByLabel('思考强度')
 await select.waitFor()
 assert.deepEqual(await select.locator('option').allTextContents(),['gpt-6-astra','gpt-5.6-sol'])
 assert.deepEqual(await effort.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value)),['high','max'])
 await select.selectOption('gpt-5.6-sol');await until(()=>writes.length===1)
 assert.deepEqual(writes[0],{model:'gpt-5.6-sol',effort:'medium'})
 await page.getByRole('textbox',{name:'设计对话'}).fill('MODEL_SWITCH_PROBE')
 await page.getByRole('button',{name:'发送',exact:true}).click();await until(()=>turns.length===1)
 assert.equal(turns[0].model,'gpt-5.6-sol');assert.equal(turns[0].effort,'medium')
 await page.getByRole('button',{name:/设置与连接/}).click()
 await page.getByRole('button',{name:'刷新模型列表'}).waitFor()
 assert.equal(await page.getByText('自定义模型名称',{exact:true}).count(),0)
 models=[{model:'gpt-6-astra',supportedReasoningEfforts:efforts('high')},{model:'new-runtime-model',supportedReasoningEfforts:efforts('medium')}]
 await page.getByRole('button',{name:'刷新模型列表'}).click();await until(()=>refreshes===1)
 await page.locator('.model-catalog code').filter({hasText:'new-runtime-model'}).waitFor()
 await mkdir('../outputs',{recursive:true})
 await page.screenshot({path:'../outputs/models-settings-desktop.png',fullPage:true})
 await page.locator('.modal-title button').click()
 await page.getByRole('textbox',{name:'设计对话'}).fill('UNAVAILABLE_MUST_NOT_SEND')
 assert.equal(await page.getByRole('button',{name:'发送',exact:true}).isDisabled(),true)
 assert.equal(await select.locator('option:checked').isDisabled(),true)
 await select.selectOption('new-runtime-model');await until(()=>writes.length===2)
 assert.equal(await page.getByRole('button',{name:'发送',exact:true}).isDisabled(),false)
 await page.setViewportSize({width:390,height:844})
 await page.reload();await select.waitFor();await select.selectOption('gpt-6-astra')
 await page.screenshot({path:'../outputs/models-mobile.png',fullPage:true})
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
 assert.deepEqual(errors,[])
 console.log('PASS: exact model IDs, legacy aliases ignored, supported effort normalization, outbound switch, refresh, removed-model blocking, mobile layout')
}finally{await browser.close()}

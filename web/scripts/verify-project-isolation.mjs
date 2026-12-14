// Local fixtures only. Deliberately hold a project creation response while the
// user opens another project, then inspect the actual outbound requests.
import {chromium} from 'playwright-core'
import assert from 'node:assert/strict'
const browser=await chromium.launch({channel:process.env.TEST_BROWSER||'msedge',headless:true})
const page=await browser.newPage({viewport:{width:1440,height:1000}})
const projects=[{id:'existing',title:'已有项目',updated:1789970000}]
const messages={existing:[{id:'old',role:'user',text:'EXISTING_PROJECT_HISTORY',created:1789970000,status:'completed'}]}
const turns=[],errors=[]
let held,creationCount=0
page.on('pageerror',e=>errors.push(e.message))
await page.route('**/api/**',async route=>{
 const path=new URL(route.request().url()).pathname,method=route.request().method()
 let value
 if(path==='/api/me')value={id:'qa',username:'隔离验证'}
 else if(path==='/api/status')value={connected:true,account:{logged_in:true},models:[{model:'gpt-6-astra'}],limits:null}
 else if(path==='/api/preferences')value={model:'gpt-6-astra',effort:'high',model_labels:{},effort_labels:{}}
 else if(path==='/api/projects'&&method==='POST'){
  creationCount++
  const project={id:'new-'+creationCount,title:'测试项目 '+creationCount,updated:1789970010}
  const finish=async()=>{projects.push(project);messages[project.id]=[];await route.fulfill({json:project})}
  if(creationCount===1){held=finish;return}
  return finish()
 }else if(path==='/api/projects')value=[...projects]
 else if(/^\/api\/projects\/[^/]+\/turn$/.test(path)){
  const id=path.split('/')[3],body=route.request().postDataJSON()
  turns.push({id,body});messages[id].push({id:'question-'+id,role:'user',text:body.text,created:1789970020,status:'completed'})
  value={thread_id:'thread-'+id,turn_id:null}
 }else if(/^\/api\/projects\/[^/]+$/.test(path)){
  const id=path.split('/')[3]
  value={project:projects.find(p=>p.id===id),messages:messages[id],files:[],active:null,delivery:{bundles:[],versions:[]},pending:[]}
 }else return route.fulfill({status:404,json:{detail:'Unknown fixture'}})
 return route.fulfill({json:value})
})
await page.routeWebSocket('**/api/projects/*/events',()=>{})
const until=async predicate=>{for(let i=0;i<100;i++){if(predicate())return;await new Promise(r=>setTimeout(r,50))}throw new Error('Fixture timed out')}
try{
 await page.goto(process.env.STUDIO_PREVIEW_URL||'http://127.0.0.1:5179')
 await page.getByText('EXISTING_PROJECT_HISTORY',{exact:true}).waitFor()
 const input=page.getByRole('textbox',{name:'设计对话'}),fresh=page.getByRole('button',{name:'新的包装项目',exact:true})
 await input.fill('EXISTING_UNSENT_DRAFT')
 await fresh.click();assert.equal(await input.inputValue(),'');assert.equal(await page.locator('.chat-message').count(),0)
 await input.fill('ABANDONED_PRODUCT');await fresh.click();assert.equal(await input.inputValue(),'')
 await input.fill('PRODUCT_A_ONLY');await page.getByRole('button',{name:'发送',exact:true}).click()
 await until(()=>held)
 await fresh.click();await input.fill('PRODUCT_B_ONLY')
 await held();await until(()=>turns.length===1)
 assert.equal(await input.inputValue(),'PRODUCT_B_ONLY')
 assert.deepEqual(turns[0],{id:'new-1',body:{text:'PRODUCT_A_ONLY',model:'gpt-6-astra',effort:'high',attachments:[]}})
 assert.equal(await page.locator('.chat-message').count(),0)
 await page.getByRole('button',{name:'发送',exact:true}).click();await until(()=>turns.length===2)
 assert.equal(turns[1].id,'new-2');assert.equal(turns[1].body.text,'PRODUCT_B_ONLY')
 assert.deepEqual(turns[1].body.attachments,[])
 await page.getByRole('button',{name:'已有项目',exact:false}).filter({has:page.locator('strong')}).click()
 await page.getByText('EXISTING_PROJECT_HISTORY',{exact:true}).waitFor()
 assert.equal(await input.inputValue(),'EXISTING_UNSENT_DRAFT')
 assert.deepEqual(errors,[])
 console.log('PASS: blank new context, fresh draft, delayed creation remains with original project, isolated requests, existing draft/history preserved')
}finally{await browser.close()}

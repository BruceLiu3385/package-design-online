<script setup>
import {computed,onMounted,onBeforeUnmount,reactive,ref} from 'vue'
import {ArrowUp,ArrowLeft,Image as ImageIcon,Plus,X,Download,LoaderCircle,Square,Paperclip,Sparkles,Package,Leaf,Type,Palette,RefreshCw,Maximize2} from 'lucide-vue-next'
import ConversationQuota from './ConversationQuota.vue'
import ImageEditor from './ImageEditor.vue'
import AdminEntry from './AdminEntry.vue'
import RetentionNotice from './RetentionNotice.vue'
import {modelsWithNames,supportedEfforts,effortNames,eventText,serviceText} from './display.js'
import {formatTimestamp,quotaBucket} from './conversation-meta.js'
import './images.css'

const user=ref(null),booting=ref(true),username=ref(''),password=ref(''),loginBusy=ref(false),error=ref('')
const projects=ref([]),selected=ref(null),state=ref(null),status=ref({}),prefs=ref({model:'',effort:'high'})
const drafts=reactive({}),fileInput=ref(null),viewer=ref(null),mobileSide=ref(false),quotaLoading=ref(false)
const editorBusy=ref(false),editorError=ref('')
let timer=null,polling=false,selection=0
const emptyDraft=()=>({text:'',references:[],ratio:'auto',background:'auto',sending:false,uploading:false})
const draft=computed(()=>drafts[selected.value||'new']||=emptyDraft())
const active=computed(()=>!!state.value?.active)
const images=computed(()=>state.value?.images||[])
const models=computed(()=>modelsWithNames(status.value.models||[]))
const modelInfo=computed(()=>models.value.find(m=>m.key===prefs.value.model))
const efforts=computed(()=>supportedEfforts(modelInfo.value))
const ready=computed(()=>status.value.connected&&status.value.account?.logged_in)
const quotaFull=computed(()=>{const b=quotaBucket(status.value.limits,prefs.value.model);return [b?.primary,b?.secondary].some(w=>typeof w?.usedPercent==='number'&&w.usedPercent>=100)})
const canSend=computed(()=>ready.value&&modelInfo.value&&draft.value.text.trim()&&!active.value&&!draft.value.sending&&!draft.value.uploading&&!quotaFull.value)
const recentMessages=computed(()=>(state.value?.messages||[]).filter(m=>m.role==='assistant'||m.role==='event'||m.role==='tool'&&m.status==='failed').slice(-3))
const templates=[
 {name:'商品主图',tag:'PRODUCT',icon:Package,tone:'product',title:'让产品成为主角',prompt:'创作一张专业电商商品主图：简洁背景、柔和棚拍光线、真实材质和精致细节。产品是：'},
 {name:'植物插画',tag:'BOTANICAL',icon:Leaf,tone:'botanical',title:'自然生长的灵感',prompt:'创作一幅精致植物插画，细腻的叶片与自然层次，适合品牌视觉使用，不添加文字。主体植物是：'},
 {name:'品牌海报',tag:'POSTER',icon:Type,tone:'poster',title:'一句话，一张好海报',prompt:'设计一张有鲜明视觉层级和留白的品牌海报。请准确保留以下文字，风格精致、有创意。品牌与海报文字是：'},
 {name:'图案纹理',tag:'PATTERN',icon:Palette,tone:'pattern',title:'把细节铺成风格',prompt:'创作一张可用于包装和品牌背景的原创图案纹理，图形有节奏、配色协调，无文字。主题与色彩偏好是：'}
]

async function api(path,options={}){
 const response=await fetch('/api'+path,{...options,headers:{...(options.body instanceof FormData?{}:{'Content-Type':'application/json'}),'X-Studio-Request':'1',...options.headers}})
 const body=await response.json().catch(()=>({}))
 if(response.status===401){user.value=null;state.value=null;projects.value=[]}
 if(!response.ok)throw new Error(typeof body.detail==='string'?body.detail:'请求失败，请稍后重试')
 return body
}
function fileUrl(path,download=false,pid=selected.value){return `/api/projects/${pid}/file/${path.split('/').map(encodeURIComponent).join('/')}?download=${download}`}
function normalizeModel(){
 if(!modelInfo.value)prefs.value.model=status.value.default_model||models.value[0]?.key||''
 if(!efforts.value.includes(prefs.value.effort))prefs.value.effort=['high',modelInfo.value?.defaultReasoningEffort,...efforts.value].find(e=>efforts.value.includes(e))||'high'
}
async function load(){
 [projects.value,status.value,prefs.value]=await Promise.all([api('/images'),api('/status'),api('/preferences')])
 normalizeModel()
 const id=sessionStorage.getItem('image-project:'+user.value.id)
 if(projects.value.some(p=>p.id===id))await select(id)
}
async function login(){loginBusy.value=true;error.value='';try{user.value=await api('/login',{method:'POST',body:JSON.stringify({username:username.value,password:password.value})});password.value='';await load()}catch(e){error.value=serviceText(e.message)}finally{loginBusy.value=false}}
async function select(id){
 const seq=++selection;selected.value=id;state.value=null;error.value='';mobileSide.value=false;viewer.value=null
 sessionStorage.setItem('image-project:'+user.value.id,id)
 try{const result=await api('/images/'+id);if(seq===selection)state.value=result}catch(e){if(seq===selection)error.value=serviceText(e.message)}
}
function newImage(){selection++;selected.value=null;state.value=null;error.value='';viewer.value=null;mobileSide.value=false;drafts.new=emptyDraft();if(user.value)sessionStorage.removeItem('image-project:'+user.value.id)}
function useTemplate(template){draft.value.text=template.prompt;document.querySelector('.image-prompt')?.focus()}
async function ensureProject(){
 if(selected.value)return selected.value
 const fresh=draft.value
 const project=await api('/images',{method:'POST',body:JSON.stringify({title:fresh.text.trim().slice(0,28)||'新的图片创作'})})
 drafts[project.id]=fresh;drafts.new=emptyDraft();selected.value=project.id
 state.value={project,images:[],messages:[],active:null};projects.value.unshift(project)
 sessionStorage.setItem('image-project:'+user.value.id,project.id)
 return project.id
}
async function send(){
 if(!canSend.value)return
 const submitted=draft.value;submitted.sending=true;error.value=''
 try{
  const pid=await ensureProject()
  await api(`/images/${pid}/turn`,{method:'POST',body:JSON.stringify({text:submitted.text,attachments:[...submitted.references],ratio:submitted.ratio,background:submitted.background,model:prefs.value.model,effort:prefs.value.effort})})
  submitted.text='';submitted.references=[]
  const snapshot=await api('/images/'+pid);if(selected.value===pid)state.value=snapshot
  projects.value=await api('/images')
 }catch(e){error.value=serviceText(e.message)}finally{submitted.sending=false}
}
async function uploadFiles(files){
 if(active.value||draft.value.uploading||draft.value.sending)return
 const target=draft.value;target.uploading=true;error.value=''
 try{
  if(files.length+target.references.length>5)throw new Error('每次最多使用 5 张参考图')
  for(const file of files){if(!['image/png','image/jpeg','image/webp'].includes(file.type))throw new Error('请选择 PNG、JPEG 或 WebP 图片');if(file.size>50*1024*1024)throw new Error('单张图片最多 50 MB')}
  const pid=await ensureProject()
  for(const file of files){const data=new FormData();data.append('file',file);const result=await api(`/images/${pid}/upload`,{method:'POST',body:data});target.references.push(result.path)}
 }catch(e){error.value=serviceText(e.message)}finally{target.uploading=false}
}
function paste(event){const files=[...event.clipboardData?.files||[]];if(files.length){event.preventDefault();uploadFiles(files)}}
function drop(event){event.preventDefault();uploadFiles([...event.dataTransfer.files])}
function editImage(image){if(active.value||draft.value.sending)return;draft.value.references=[image.path];draft.value.text='基于这张图片修改：';viewer.value=null;document.querySelector('.image-prompt')?.focus()}
function viewImage(image){editorError.value='';viewer.value={...image,pid:selected.value}}
async function submitEdit(request){
 if(editorBusy.value||active.value||!viewer.value||!ready.value||!modelInfo.value||quotaFull.value)return
 const pid=viewer.value.pid;editorBusy.value=true;editorError.value=''
 try{
  const attachments=[request.edit.source]
  if(request.guide){const data=new FormData();data.append('file',request.guide);const uploaded=await api(`/images/${pid}/upload`,{method:'POST',body:data});request.edit.guide=uploaded.path;attachments.push(uploaded.path)}
  await api(`/images/${pid}/turn`,{method:'POST',body:JSON.stringify({text:request.text,attachments,edit:request.edit,ratio:request.ratio,background:request.background,model:prefs.value.model,effort:prefs.value.effort})})
  viewer.value=null
  const snapshot=await api('/images/'+pid);if(selected.value===pid)state.value=snapshot
  projects.value=await api('/images')
 }catch(e){editorError.value=serviceText(e.message)}finally{editorBusy.value=false}
}
async function interrupt(){try{await api(`/projects/${selected.value}/interrupt`,{method:'POST'});await poll()}catch(e){error.value=serviceText(e.message)}}
async function refreshStatus(){quotaLoading.value=true;try{status.value=await api('/status?refresh_limits=true');normalizeModel()}catch(e){error.value=serviceText(e.message)}finally{quotaLoading.value=false}}
async function poll(){
 if(!user.value||polling||document.visibilityState==='hidden')return
 polling=true;const pid=selected.value,seq=selection
 try{
  if(pid){const snapshot=await api('/images/'+pid);if(seq===selection&&selected.value===pid)state.value=snapshot}
  projects.value=await api('/images')
 }catch(e){if(seq===selection)error.value=serviceText(e.message)}finally{polling=false}
}
onMounted(async()=>{
 try{user.value=await api('/me');await load()}catch(e){if(user.value)error.value=serviceText(e.message)}finally{booting.value=false}
 let ticks=0
 timer=setInterval(()=>{ticks++;poll();if(ticks%20===0&&user.value)refreshStatus()},3000)
})
onBeforeUnmount(()=>{clearInterval(timer);selection++})
</script>

<template>
 <div v-if="booting" class="boot"><LoaderCircle class="spin"/>正在连接图片工作室…</div>
 <main v-else-if="!user" class="image-login"><form class="login-form" @submit.prevent="login"><div class="image-login-mark"><ImageIcon :size="28"/></div><span class="image-eyebrow">崇伍科技 · 图片工作室</span><h1>让灵感，成为图像。</h1><p>使用包装工作台的同一账号登录。</p><label>账号<input v-model="username" autocomplete="username" required></label><label>密码<input v-model="password" type="password" autocomplete="current-password" required></label><p v-if="error" class="error-text" role="alert">{{error}}</p><button class="primary login-button" :disabled="loginBusy">{{loginBusy?'正在登录…':'进入图片工作室'}}</button><a class="image-back" href="/">返回包装工作台</a></form></main>
 <div v-else class="image-studio" :class="{'image-side-open':mobileSide}" :inert="viewer?true:undefined">
  <aside class="image-sidebar">
   <a class="image-brand" href="/images"><span><ImageIcon :size="23"/></span><div><b>崇伍科技</b><small>图片工作室</small></div></a>
   <button class="primary image-new" :disabled="draft.sending||draft.uploading" @click="newImage"><Plus :size="17"/>新的图片创作</button>
   <div class="image-sidebar-label">我的图片项目 <span>{{projects.length}}</span></div>
   <nav class="image-history" aria-label="图片项目"><button v-for="p in projects" :key="p.id" :class="{selected:p.id===selected}" :disabled="draft.sending||draft.uploading" @click="select(p.id)"><LoaderCircle v-if="p.active" class="spin" :size="15"/><ImageIcon v-else :size="15"/><span><strong>{{p.title}}</strong><small>{{p.active?'正在生成 · 后台继续':formatTimestamp(p.updated).slice(0,10)}}</small></span></button><p v-if="!projects.length">你的图片和创作历史<br>会自动保存在这里。</p></nav>
   <div class="image-sidebar-foot"><AdminEntry :user="user"/><a class="image-back" href="/" target="_blank" rel="noopener"><ArrowLeft :size="15"/>包装印刷工作台</a><div class="image-user"><span>{{user.username.slice(0,1).toUpperCase()}}</span><div><b>{{user.username}}</b><small>{{ready?'生图服务已连接':'生图服务待连接'}}</small></div></div><ConversationQuota :status="status" :model="prefs.model" :loading="quotaLoading" @refresh="refreshStatus"/></div>
  </aside>
  <main class="image-main" @dragover.prevent @drop="drop">
   <header class="image-header"><button class="icon-button image-mobile-toggle" aria-label="显示图片项目" @click="mobileSide=!mobileSide"><ImageIcon :size="19"/></button><span><ImageIcon :size="16"/>{{state?.project?.title||'图片创作'}}</span><a href="/" target="_blank" rel="noopener">包装工作台 <ArrowLeft :size="14"/></a></header>
   <div class="image-content">
    <section v-if="!images.length&&!state?.messages?.length" class="image-welcome"><span class="image-eyebrow">IMAGE STUDIO</span><h1>把灵感变成图像。</h1><p>描述你的想法，或从一个创作方向开始。</p><div class="image-templates"><button v-for="t in templates" :key="t.name" :class="['image-template',t.tone]" @click="useTemplate(t)"><div class="template-art"><span>{{t.tag}}</span><component :is="t.icon" :size="70" :stroke-width="1.15"/><i></i><b>{{t.title}}</b></div><div class="template-caption"><strong>{{t.name}}</strong><Plus :size="16"/></div></button></div></section>
    <section v-if="images.length" class="image-results"><div class="image-section-title"><h1>创作结果</h1><span>{{images.length}} 张原图 · 自动保存</span></div><div class="image-grid"><article v-for="im in images" :key="im.item_id" class="image-result"><button class="image-result-preview" :aria-label="'查看图片 '+im.width+' × '+im.height" @click="viewImage(im)"><img :src="fileUrl(im.path)" :alt="im.prompt" loading="lazy"><span><Maximize2 :size="15"/>查看原图</span></button><div class="image-result-meta"><p>{{im.prompt}}</p><small>{{im.width}} × {{im.height}} px</small><div><button :disabled="active||draft.sending" @click="editImage(im)"><Sparkles :size="14"/>继续修改</button><a :href="fileUrl(im.path,true)" download><Download :size="14"/>下载原图</a></div></div></article></div></section>
    <div v-if="active||draft.sending" class="image-progress" role="status"><LoaderCircle class="spin" :size="21"/><div><b>正在创作图片</b><p>通常需要几分钟。切换页面后任务会在后台继续。</p></div><button v-if="active" @click="interrupt"><Square :size="12"/>停止</button></div>
    <div v-if="recentMessages.length" class="image-messages"><div v-for="message in recentMessages" :key="message.id" :class="{'image-message-error':message.status==='failed'}"><small>{{message.role==='assistant'?'创作助手':'服务消息'}} · {{formatTimestamp(message.created)}}</small><p>{{message.role==='event'?eventText(message):message.text}}</p></div></div>
   </div>
   <form class="image-composer" @submit.prevent="send">
    <RetentionNotice :user="user"/>
    <p v-if="error" class="image-error" role="alert">{{error}}</p><p v-if="quotaFull" class="image-error">当前模型的订阅额度已用尽，请等待恢复或在包装工作台切换账号。</p><p v-if="!ready" class="image-error">生图服务尚未连接。请在包装工作台的“设置与连接”中检查账号。</p>
    <div v-if="draft.references.length" class="image-reference-list"><div v-for="(path,i) in draft.references" :key="path"><img :src="fileUrl(path)" alt="参考图片"><button type="button" aria-label="移除参考图片" :disabled="active||draft.sending" @click="draft.references.splice(i,1)"><X :size="12"/></button></div><span>参考图 · {{draft.references.length}} / 5</span></div>
    <div class="image-prompt-wrap"><textarea v-model="draft.text" class="image-prompt" aria-label="图片描述" maxlength="32000" placeholder="描述你想生成的图片，或上传图片并说明修改要求…" :disabled="active||draft.sending" @paste="paste" @keydown.enter="e=>{if(!e.shiftKey&&!e.isComposing){e.preventDefault();send()}}"></textarea><div class="image-prompt-tools"><button type="button" class="icon-button" aria-label="上传参考图" title="上传参考图，支持拖入或粘贴图片" :disabled="active||draft.uploading||draft.sending" @click="fileInput.click()"><LoaderCircle v-if="draft.uploading" class="spin" :size="18"/><Paperclip v-else :size="18"/></button><select v-model="draft.ratio" aria-label="图片比例" :disabled="active||draft.sending"><option value="auto">自动比例</option><option value="square">正方形 1:1</option><option value="portrait">竖图 2:3</option><option value="landscape">横图 3:2</option></select><select v-model="draft.background" aria-label="图片背景" :disabled="active||draft.sending"><option value="auto">自动背景</option><option value="opaque">不透明背景</option><option value="transparent">透明背景</option></select><select v-model="prefs.model" aria-label="创作模型" :disabled="active||draft.sending" @change="normalizeModel"><option v-if="!models.length" value="">暂无可用模型</option><option v-for="m in models" :key="m.key" :value="m.key">{{m.label}}</option></select><button type="button" class="icon-button image-refresh" title="刷新连接和额度" @click="refreshStatus"><RefreshCw :size="15"/></button><button class="image-submit" aria-label="生成图片" :disabled="!canSend"><LoaderCircle v-if="draft.sending" class="spin" :size="19"/><ArrowUp v-else :size="21"/></button></div></div>
    <div class="image-composer-foot"><span>订阅内置生图 · 每次一张 · 原图保存</span><span>Enter 生成 · Shift + Enter 换行</span></div><input ref="fileInput" type="file" accept="image/png,image/jpeg,image/webp" multiple hidden @change="e=>{uploadFiles([...e.target.files]);e.target.value=''}">
   </form>
  </main>
 </div>
 <ImageEditor v-if="viewer" :key="viewer.path" :image="viewer" :url="fileUrl(viewer.path,false,viewer.pid)" :download-url="fileUrl(viewer.path,true,viewer.pid)" :busy="editorBusy||active||draft.sending||draft.uploading" :ready="ready&&!!modelInfo&&!quotaFull" :error="editorError" @close="viewer=null" @submit="submitEdit"/>
</template>

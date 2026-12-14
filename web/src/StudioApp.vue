<script setup>
import {computed,nextTick,onMounted,onBeforeUnmount,ref,reactive} from 'vue'
import {marked} from 'marked'
import DOMPurify from 'dompurify'
import {Package,Plus,MessageSquare,FolderOpen,Settings2,Paperclip,ArrowUp,Square,X,LoaderCircle,PanelLeftClose,PanelRightClose,Image,FileText,Download,RefreshCw,LogOut,ChevronRight,Check,AlertCircle,Sparkles,History,Maximize2,Pencil} from 'lucide-vue-next'
import {modelsWithNames,effortNames,supportedEfforts,serviceText,eventText,isCapacityError} from './display.js'
import {projectFile,draftFor,freshProjectDraft,createProjectForDraft,clearSubmitted,mergeProjectName,conversationMessages} from './workspace.js'
import './conversation.css'
import ConverterSettings from './ConverterSettings.vue'
import ChatGPTAccounts from './ChatGPTAccounts.vue'
import AdminEntry from './AdminEntry.vue'
import RetentionNotice from './RetentionNotice.vue'
import ConversationQuota from './ConversationQuota.vue'
import {formatTimestamp,timestampISO,quotaBucket,conversationTimeZone} from './conversation-meta.js'

const user=ref(null),booting=ref(true),username=ref(''),password=ref(''),loginError=ref(''),loginBusy=ref(false)
const projects=ref([]),selected=ref(null),state=ref(null),status=ref({}),prefs=ref({model:'',effort:'high',model_labels:{},effort_labels:{}})
const drafts=reactive({}),cache=new Map(),chatScroll=ref(null),fileInput=ref(null)
const currentDraft=computed(()=>draftFor(drafts,selected.value))
const prompt=computed({get:()=>currentDraft.value.text,set:v=>currentDraft.value.text=v})
const attachments=computed({get:()=>currentDraft.value.attachments,set:v=>currentDraft.value.attachments=v})
const sending=computed(()=>currentDraft.value.sending),uploading=computed(()=>currentDraft.value.uploading)
const deliveries=computed(()=>state.value?.delivery||{bundles:[],versions:[]})
const latestBundle=computed(()=>deliveries.value.bundles[0])
const downloadsOpen=ref(false),switching=ref(false)
const renameTarget=ref(null),renameTitle=ref(''),renameBusy=ref(false),renameError=ref(''),renameInput=ref(null)
const visibleMessages=computed(()=>conversationMessages(state.value?.messages||[]))
const lastCapacityError=computed(()=>{const m=visibleMessages.value.at(-1);return m?.role==='event'&&m.status==='failed'&&isCapacityError(m.text)?m:null})
function prepareContinuation(){if(!prompt.value.trim()){prompt.value='请从上次中断处继续。先检查现有文件和已完成的步骤，完成剩余工作，避免重复生成已完成的文件。';document.querySelector('textarea[aria-label="设计对话"]')?.focus()}}
const anyActive=computed(()=>projects.value.some(p=>p.active)||active.value)
const quotaLoading=ref(false),quotaError=ref(''),modelsLoading=ref(false),modelsError=ref('')

const settings=ref(false),draft=ref(null),saving=ref(false),side=ref(window.innerWidth>760),inspector=ref(window.innerWidth>1100),resource=ref('all'),toast=ref(''),previewOpen=ref(false),reportOpen=ref(false),wsState=ref('connecting'),autoScroll=ref(true)
let socket=null,reconnectTimer=null,statusTimer=null,projectsTimer=null,toastTimer=null,selectSequence=0
const active=computed(()=>!!state.value?.active),files=computed(()=>state.value?.files||[]),report=computed(()=>state.value?.report),project=computed(()=>state.value?.project)
const fileList=computed(()=>files.value.filter(f=>resource.value==='source'?f.path.startsWith('source/'):resource.value==='history'?/^history\/[^/]+\/artwork.svg$/.test(f.path):resource.value==='output'?f.path.startsWith('output/')&&!f.path.endsWith('/latest.json'):!f.path.startsWith('history/')&&!f.path.startsWith('preview/')))
const modelOptions=computed(()=>modelsWithNames(status.value.models||[]))
const modelInfo=computed(()=>modelOptions.value.find(m=>m.key===prefs.value.model)),efforts=computed(()=>supportedEfforts(modelInfo.value))
const effortLabel=e=>prefs.value.effort_labels?.[e]||effortNames[e]
const aiReady=computed(()=>status.value.connected&&status.value.account?.logged_in)
const quotaBlock=computed(()=>{const bucket=quotaBucket(status.value.limits,prefs.value.model);return [bucket?.primary,bucket?.secondary].find(w=>typeof w?.usedPercent==='number'&&w.usedPercent>=100)})
const resetLabel=computed(()=>quotaBlock.value?.resetsAt?new Date(quotaBlock.value.resetsAt*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'稍后')
const previewUrl=computed(()=>state.value?.preview?.updated&&!state.value.preview.error?fileUrl('preview/preview.png')+'&v='+state.value.preview.updated:null)
const pending=computed(()=>state.value?.pending?.[0]),canSend=computed(()=>prompt.value.trim()&&!sending.value&&!uploading.value&&((!!pending.value)||aiReady.value&&!quotaBlock.value&&(active.value||!!modelInfo.value&&efforts.value.includes(prefs.value.effort))))
const nativeJob=computed(()=>state.value?.native_jobs?.find(j=>j.version===report.value?.version))
const nativeStatus=s=>({queued:'排队中，等待转换器',running:'转换器处理中',failed:'转换失败，可重试',generated:'已生成并验证',needs_illustrator:'待提交转换'}[s]||s)
async function requestNative(){await attempt(async()=>{await api(`/projects/${selected.value}/native-ai`,{method:'POST',body:JSON.stringify({version:report.value.version})});notify('AI 转换任务已加入队列')})}
function notify(text){toast.value=serviceText(text);clearTimeout(toastTimer);toastTimer=setTimeout(()=>toast.value='',7000)}
async function attempt(fn){try{return await fn()}catch(e){notify(e.message)}}
async function api(path,options={}){const res=await fetch('/api'+path,{...options,headers:{...(options.body instanceof FormData?{}:{'Content-Type':'application/json'}),'X-Studio-Request':'1',...options.headers}});const data=await res.json().catch(()=>({}));if(res.status===401&&!path.endsWith('/login')){user.value=null;closeSocket()}if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'请求失败，请检查输入');return data}
function fileUrl(path,download=false){return `/api/projects/${selected.value}/file/${path.split('/').map(encodeURIComponent).join('/')}?download=${download}`}
function fileName(file){return file.name.replace(/^[a-f0-9]{8}_/,'')}
function size(n){return n<1024?n+' B':n<1048576?(n/1024).toFixed(0)+' KB':(n/1048576).toFixed(1)+' MB'}
function date(n){return new Date(n*1000).toLocaleDateString('zh-CN',{timeZone:conversationTimeZone,month:'short',day:'numeric'})}
function markdown(text){
 const html=DOMPurify.sanitize(marked.parse(text||'',{breaks:true}),{FORBID_TAGS:['style','iframe','form','input','button'],FORBID_ATTR:['style']})
 const doc=new DOMParser().parseFromString(html,'text/html')
 for(const node of doc.querySelectorAll('a,img')){
  const attr=node.tagName==='IMG'?'src':'href',value=node.getAttribute(attr)||''
  const relative=projectFile(value,selected.value)
  if(relative){node.setAttribute(attr,fileUrl(relative,node.tagName!=='IMG'&&!/\.(png|jpe?g|webp)$/i.test(relative)));if(node.tagName==='A'){node.setAttribute('target','_blank');node.setAttribute('rel','noopener')}}
  else if(node.tagName==='IMG')node.remove()
  else if(!/^https?:\/\//i.test(value))node.removeAttribute('href')
  else{node.setAttribute('target','_blank');node.setAttribute('rel','noopener noreferrer')}
 }
 return doc.body.innerHTML
}
async function login(){loginBusy.value=true;try{user.value=await api('/login',{method:'POST',body:JSON.stringify({username:username.value,password:password.value})});password.value='';await load()}catch(e){loginError.value=serviceText(e.message)}finally{loginBusy.value=false}}
async function load(){[projects.value,status.value,prefs.value]=await Promise.all([api('/projects'),api('/status'),api('/preferences')]);normalizeEffort();if(projects.value.length)await select(projects.value[0].id)}
async function refreshStatus(force=false){
 if(!user.value||quotaLoading.value)return
 const owner=user.value.id;quotaLoading.value=true
 try{const value=await api('/status'+(force?'?refresh_limits=true':''));if(user.value?.id===owner){status.value=value;normalizeEffort();quotaError.value=''}}
 catch{if(user.value?.id===owner)quotaError.value='刷新失败'}
 finally{quotaLoading.value=false}
}
async function refreshModels(){
 if(modelsLoading.value)return
 modelsLoading.value=true;modelsError.value=''
 try{status.value=await api('/status?refresh_models=true');normalizeEffort();if(!status.value.models_error)notify('可用模型列表已刷新')}
 catch(e){modelsError.value=serviceText(e.message)}
 finally{modelsLoading.value=false}
}
function refreshVisibleStatus(){if(document.visibilityState==='visible')refreshStatus()}
function normalizeEffort(){
 if(!prefs.value.model&&status.value.default_model)prefs.value.model=status.value.default_model
 if(!efforts.value.includes(prefs.value.effort))prefs.value.effort=[modelInfo.value?.defaultReasoningEffort,'high',...efforts.value].find(e=>efforts.value.includes(e))||'high'
}
async function updateSelection(){normalizeEffort();await attempt(async()=>{prefs.value=await api('/preferences',{method:'PUT',body:JSON.stringify({model:prefs.value.model,effort:prefs.value.effort})})})}
function openSettings(){draft.value=JSON.parse(JSON.stringify(prefs.value));settings.value=true}
async function saveSettings(){saving.value=true;try{prefs.value=await api('/preferences',{method:'PUT',body:JSON.stringify({effort_labels:draft.value.effort_labels})});settings.value=false;notify('显示名称已保存')}catch(e){notify(e.message)}finally{saving.value=false}}
function closeSocket(){clearTimeout(reconnectTimer);if(socket){socket.onopen=null;socket.onmessage=null;socket.onclose=null;socket.onerror=null;socket.close();socket=null}}
function saveView(){if(selected.value&&state.value)cache.set(selected.value,state.value);currentDraft.value.scroll=chatScroll.value?.scrollTop||0;currentDraft.value.follow=autoScroll.value}
function applyProject(value){
 const index=projects.value.findIndex(p=>p.id===value.id)
 if(index>=0)projects.value[index]={...projects.value[index],...mergeProjectName(projects.value[index],value)}
 const saved=cache.get(value.id);if(saved)saved.project=mergeProjectName(saved.project,value)
 if(state.value?.project?.id===value.id)state.value.project=mergeProjectName(state.value.project,value)
}
function mergeSnapshot(value){
 const known=[cache.get(value.project.id)?.project,projects.value.find(p=>p.id===value.project.id),state.value?.project?.id===value.project.id?state.value.project:null].filter(Boolean).sort((a,b)=>(b.title_revision||0)-(a.title_revision||0))[0]
 value.project=mergeProjectName(known,value.project);return value
}
async function refreshProjects(){if(user.value){const rows=await api('/projects');projects.value=rows.map(p=>mergeProjectName(projects.value.find(old=>old.id===p.id),p));for(const p of projects.value)applyProject(p)}}
async function openRename(value){renameTarget.value={id:value.id,title:value.title};renameTitle.value=value.title;renameError.value='';await nextTick();renameInput.value?.focus();renameInput.value?.select()}
async function saveRename(){
 const target=renameTarget.value,title=renameTitle.value.trim();if(!target||renameBusy.value)return
 if(!title){renameError.value='请输入项目名称';return}
 renameBusy.value=true;renameError.value=''
 try{const updated=await api('/projects/'+target.id,{method:'PATCH',body:JSON.stringify({title})});applyProject(updated);renameTarget.value=null;notify('项目名称已保存')}
 catch(e){renameError.value=e.message}finally{renameBusy.value=false}
}
async function select(id){
 const seq=++selectSequence;saveView();closeSocket();selected.value=id;state.value=cache.get(id)||null;switching.value=true;reportOpen.value=false;downloadsOpen.value=false;previewOpen.value=false
 autoScroll.value=currentDraft.value.follow;if(window.innerWidth<760)side.value=false
 await nextTick();if(chatScroll.value)chatScroll.value.scrollTop=currentDraft.value.scroll
 try{const response=await api('/projects/'+id);if(seq!==selectSequence)return;const snapshot=mergeSnapshot(response);state.value=snapshot;cache.set(id,snapshot);openSocket(id);if(autoScroll.value)scrollChat();else nextTick(()=>{if(chatScroll.value)chatScroll.value.scrollTop=currentDraft.value.scroll})}
 finally{if(seq===selectSequence)switching.value=false}
}
function openSocket(id){
 if(id!==selected.value||!user.value)return;wsState.value='connecting'
 const ws=new WebSocket(`${location.protocol==='https:'?'wss:':'ws:'}//${location.host}/api/projects/${id}/events`);socket=ws
 const current=()=>socket===ws&&id===selected.value
 ws.onopen=()=>{if(current())wsState.value='connected'}
 ws.onmessage=e=>{
  if(!current())return;const ev=JSON.parse(e.data)
  if(ev.type==='resync'){attempt(()=>select(id));return}
  if(ev.type==='snapshot'){state.value=mergeSnapshot(ev);refreshProjects().catch(()=>{})}
  else if(!state.value)return
  else if(ev.type==='delta'){let m=state.value.messages.find(m=>m.id===ev.id);if(!m){m={id:ev.id,role:'assistant',text:'',status:'streaming'};state.value.messages.push(m)}m.text+=ev.delta}
  else if(ev.type==='messages')state.value.messages=ev.messages
  else if(ev.type==='project')applyProject(ev.project)
  else if(ev.type==='active'){state.value.active=ev.turn_id;const p=projects.value.find(p=>p.id===id);if(p)p.active=ev.turn_id}
  else if(ev.type==='preview'){state.value.preview=ev.preview;if(ev.files)state.value.files=ev.files;if(ev.spec)state.value.spec=ev.spec;if(state.value.report)state.value.report.stale=true}
  else if(ev.type==='files')state.value.files=ev.files
  else if(ev.type==='pending')state.value.pending=ev.pending
  cache.set(id,state.value);scrollChat()
 }
 ws.onclose=()=>{if(current()){wsState.value='disconnected';reconnectTimer=setTimeout(()=>openSocket(id),2500)}}
 ws.onerror=()=>{if(current())wsState.value='disconnected'}
}
function scrollChat(){nextTick(()=>{if(chatScroll.value&&autoScroll.value)chatScroll.value.scrollTop=chatScroll.value.scrollHeight})}
function trackScroll(){const el=chatScroll.value;if(el)autoScroll.value=el.scrollHeight-el.scrollTop-el.clientHeight<100}
function newChat(){saveView();++selectSequence;closeSocket();freshProjectDraft(drafts);selected.value=null;state.value=null;switching.value=false;autoScroll.value=true;if(window.innerWidth<760)side.value=false}
async function ensureProject(title='未命名包装项目'){
 if(selected.value)return selected.value
 const seq=selectSequence,original=currentDraft.value
 const p=await createProjectForDraft(drafts,original,()=>api('/projects',{method:'POST',body:JSON.stringify({title:title.trim().replace(/\s+/g,' ').slice(0,40)||'未命名包装项目'})}))
 await refreshProjects();if(seq===selectSequence)await select(p.id)
 return p.id
}
async function send(){
 if(!canSend.value||switching.value)return
 const origin=currentDraft.value,text=origin.text,refs=[...origin.attachments],req=pending.value,wasActive=active.value,model=prefs.value.model,effort=prefs.value.effort
 origin.sending=true;autoScroll.value=true
 try{const id=await ensureProject()
  if(req){await api(`/projects/${id}/answer/${req.id}`,{method:'POST',body:JSON.stringify(Object.fromEntries(req.questions.map(q=>[q.id,text])))});if(selected.value===id)state.value.pending=state.value.pending.filter(p=>p.id!==req.id)}
  else await api(`/projects/${id}/${wasActive?'steer':'turn'}`,{method:'POST',body:JSON.stringify({text,model,effort,attachments:refs})})
  clearSubmitted(origin,text,refs);await refreshProjects()
 }catch(e){notify(e.message)}finally{origin.sending=false}
}
async function uploadFiles(list){
 if(active.value||switching.value){notify('请等待当前项目修改完成后再上传素材');return}
 const origin=currentDraft.value;origin.uploading=true
 try{const id=await ensureProject()
  for(const file of list){if(file.size>50*1024*1024)throw new Error(file.name+' 超过 50 MB，请拆分后上传');const data=new FormData();data.append('file',file);const result=await api(`/projects/${id}/upload`,{method:'POST',body:data});origin.attachments.push(result.path)}
  notify('素材已加入对应项目的对话');const snapshot=mergeSnapshot(await api('/projects/'+id));cache.set(id,snapshot);if(selected.value===id)state.value=snapshot
 }catch(e){notify(e.message)}finally{origin.uploading=false}
}
function drop(e){e.preventDefault();uploadFiles([...e.dataTransfer.files])}
function paste(e){const list=[...e.clipboardData.items].filter(i=>i.kind==='file').map(i=>i.getAsFile()).filter(Boolean);if(list.length){e.preventDefault();uploadFiles(list)}}
async function restore(file){await attempt(async()=>{state.value=await api(`/projects/${selected.value}/restore/${file.path.split('/')[1]}`,{method:'POST'});notify('已恢复历史，恢复前画稿已另存')})}
async function logout(){await api('/logout',{method:'POST'});closeSocket();user.value=null;newChat();cache.clear();for(const key of Object.keys(drafts))delete drafts[key];projects.value=[];settings.value=false}
onMounted(async()=>{try{user.value=await api('/me');await load()}catch{}finally{booting.value=false}statusTimer=setInterval(()=>refreshStatus(),60000);projectsTimer=setInterval(()=>refreshProjects().catch(()=>{}),3000);document.addEventListener('visibilitychange',refreshVisibleStatus)})
onBeforeUnmount(()=>{closeSocket();clearInterval(statusTimer);clearInterval(projectsTimer);clearTimeout(toastTimer);document.removeEventListener('visibilitychange',refreshVisibleStatus)})
</script>

<template>
 <div v-if="booting" class="boot"><LoaderCircle class="spin"/> 正在连接工作台…</div>
 <div v-else-if="!user" class="login-screen"><div class="login-art"><div class="brand"><Package/> AI Packaging Studio</div><div class="login-heading"><span class="eyebrow">IDEA → ARTWORK → PRINT</span><h1>让好产品，<br>拥有好包装。</h1><p>从第一张参考图，到最后一毫米。<br>在对话中，把每一个设计细节做到位。</p></div><div class="box-composition"><div class="mock-box box-back"><span>FORM<br>FOLLOWS<br>FEELING.</span><i>DESIGN EXPLORATION / 01</i></div><div class="mock-box box-front"><small>PACKAGING STUDY</small><div class="orb"></div><strong>A new<br>perspective.</strong><i>CRAFTED WITH INTENTION</i></div></div></div><div class="login-form-wrap"><form class="login-form" @submit.prevent="login"><div class="small-icon"><MessageSquare/></div><h2>进入设计工作台</h2><p>继续你的创作，让想法逐步成形。</p><label>账号<input v-model="username" autocomplete="username" required></label><label>密码<input v-model="password" type="password" autocomplete="current-password" required></label><p class="error-text">{{loginError}}</p><button class="primary login-button" :disabled="loginBusy"><LoaderCircle v-if="loginBusy" class="spin" :size="17"/>登录工作台</button><div class="login-note">私人包装工作空间 · 0.8.0</div></form></div></div>
 <div v-else class="conversation-shell" :class="{'hide-left':!side,'hide-right':!inspector}">
  <aside class="project-sidebar"><div class="cw-brand"><div><Package :size="24"/></div><span><strong>崇伍科技</strong><small>包装印刷设计</small></span><button class="icon-button mobile-close" title="关闭项目栏" @click="side=false"><X :size="17"/></button></div><button class="primary new-chat" title="创建独立对话，不带入其他项目的历史和资料" @click="newChat"><Plus :size="18"/>新的包装项目</button><div class="sidebar-caption">我的设计项目 <span>{{projects.length}}</span></div><div class="project-history"><div v-for="p in projects" :key="p.id" class="project-row" :class="{selected:p.id===selected}"><button class="project-open" :title="p.title" @click="attempt(()=>select(p.id))"><LoaderCircle v-if="p.active" class="spin" :size="15"/><MessageSquare v-else :size="15"/><span><strong>{{p.title}}</strong><small>{{p.waiting?'等待回复':p.active?'正在处理 · 后台继续':date(p.updated)}}</small></span></button><button class="project-rename" :aria-label="'重命名项目：'+p.title" title="重命名项目" @click.stop="openRename(p)"><Pencil :size="14"/></button></div><p v-if="!projects.length">从一段对话开始，<br>项目与修改会自动保存。</p></div><div class="cw-profile"><span class="connection"><i class="status-dot" :class="{live:aiReady}"></i>{{aiReady?'基础服务已连接':'基础服务待连接'}}<small>0.9.0</small></span><button @click="openSettings"><span class="avatar">{{user.username.slice(0,1).toUpperCase()}}</span><span><b>{{user.username}}</b><small>设置与连接</small></span><Settings2 :size="17"/></button><AdminEntry :user="user"/><a class="packaging-image-entry" href="/images/" target="_blank" rel="noopener"><Image :size="17"/><span>图片生成</span><ChevronRight :size="14"/></a><ConversationQuota :status="status" :model="prefs.model" :loading="quotaLoading" :error="quotaError" @refresh="refreshStatus(true)"/></div></aside>
  <main class="conversation-main"><header class="conversation-header"><button class="icon-button" title="显示或隐藏项目" @click="side=!side"><PanelLeftClose :size="18"/></button><span>工作空间 <ChevronRight :size="12"/><button v-if="project" class="project-title-button" :title="project.title" aria-label="重命名当前项目" @click="openRename(project)"><b>{{project.title}}</b><Pencil :size="13"/></button><b v-else>新的设计，新的可能</b></span><button class="icon-button" title="显示或隐藏素材与交付" @click="inspector=!inspector"><PanelRightClose :size="18"/></button></header>
   <div class="conversation-scroll" ref="chatScroll" @scroll="trackScroll"><div v-if="switching&&!state" class="switch-loading"><LoaderCircle class="spin" :size="18"/>正在恢复项目…</div><div v-else-if="!state?.messages?.length" class="conversation-welcome"><span class="eyebrow">YOUR PACKAGING DESIGN PARTNER</span><div class="welcome-head"><div><h1>好包装，<br>从一次对话开始。</h1><p>上传产品资料，告诉我你的想法。<br>从设计方向到局部修改，都在这里继续。</p></div><div class="welcome-box"><Package :size="90" :stroke-width=".7"/><span>CRAFTED WITH INTENTION</span></div></div><div class="welcome-prompts"><button @click="prompt='请查看我上传的产品资料和参考图，和我一起确定包装的设计方向。'"><Sparkles :size="18"/><b>从灵感开始</b><small>产品资料、参考图与设计方向</small></button><button @click="prompt='请检查现有包装稿，按我接下来的要求调整文字、尺寸和排版。'"><FileText :size="18"/><b>打磨已有设计</b><small>改文案、改尺寸、改布局</small></button><button @click="prompt='基于当前设计，探索不同构图与视觉语言的包装方案。'"><Image :size="18"/><b>探索更多风格</b><small>让构图、字体与视觉表达焕新</small></button><button @click="prompt='请检查当前稿件并准备三份 PDF 和一个原生 AI 的交付，说明真实完成情况与待处理项。'"><Download :size="18"/><b>准备印刷交付</b><small>三份 PDF · 原生 AI · 检查清单</small></button></div><p class="welcome-foot">无需填写设计流程表，直接描述需求即可。尺寸未知时先做草稿。</p></div>
    <div class="conversation-messages"><article v-for="m in visibleMessages" :key="m.id" :class="['chat-message',m.role]"><template v-if="m.role==='tool'"><details><summary><LoaderCircle v-if="m.status==='running'" class="spin" :size="13"/><Check v-else :size="13"/>{{serviceText(m.text)}}</summary><pre>{{serviceText(m.detail)}}</pre></details></template><template v-else><time v-if="m.role==='user'||m.role==='event'" class="message-time" :datetime="timestampISO(m.created)" :title="(m.role==='user'?'提问时间':'事件发生时间')+' · 北京时间（UTC+08:00）'">{{formatTimestamp(m.created)}}<span>北京时间</span></time><div v-if="m.role==='assistant'" class="chat-author"><Package :size="17"/>设计伙伴</div><div v-if="m.role==='assistant'" class="chat-markdown" v-html="markdown(m.text)"></div><div v-else class="chat-text">{{m.role==='event'?eventText(m):m.text}}</div><span v-if="['failed','interrupted'].includes(m.status)" class="message-status">{{m.status==='failed'?'未完成':'已停止'}}</span><span v-if="m.status==='streaming'" class="typing-cursor"></span><button v-if="m.id===lastCapacityError?.id&&!active" class="capacity-continue" :disabled="!!prompt.trim()||sending" title="填入输入框，检查后发送；可先切换其他模型" @click="prepareContinuation">填入继续要求</button></template></article><div v-if="active" class="working-note"><LoaderCircle class="spin" :size="14"/>正在处理 · 可以继续补充要求</div><div v-if="pending" class="inline-question"><div v-for="q in pending.questions" :key="q.id"><b>{{q.question}}</b><div v-if="q.options" class="answer-options"><button v-for="option in q.options" @click="prompt=option.label">{{option.label}}</button></div></div><small>在下方对话框直接回复。</small></div></div>
   </div>
   <div class="conversation-composer" @dragover.prevent @drop="drop"><RetentionNotice :user="user"/><div v-if="aiReady&&!modelInfo&&!active" class="chat-quota"><AlertCircle :size="14"/><span>当前所选模型不可用，请选择列表中的模型或刷新列表。</span><button type="button" class="text-button" :disabled="modelsLoading" @click="refreshModels">刷新</button></div><div v-if="quotaBlock" class="chat-quota"><AlertCircle :size="14"/><span>当前模型额度已用尽 · 预计 {{resetLabel}} 恢复。素材与交付文件仍可使用。</span></div><div v-if="attachments.length" class="chat-attachments"><span v-for="(a,i) in attachments" :key="a"><Paperclip :size="12"/>{{a.split('/').pop().replace(/^[a-f0-9]{8}_/,'')}}<button title="移除附件" @click="attachments.splice(i,1)"><X :size="12"/></button></span></div><div class="chat-input"><textarea v-model="prompt" aria-label="设计对话" :placeholder="pending?'回复上面的提问…':active?'继续补充要求，发送后会加入当前工作…':'告诉我产品、设计想法或任何修改要求…'" @paste="paste" @keydown.enter="e=>{if(!e.shiftKey&&!e.isComposing){e.preventDefault();send()}}"></textarea><div class="chat-input-toolbar"><button class="icon-button" title="上传任意格式附件（每文件最多 50 MB；可拖入或粘贴图片）" :disabled="active||uploading||switching" @click="fileInput.click()"><LoaderCircle v-if="uploading" class="spin" :size="17"/><Paperclip v-else :size="18"/></button><select aria-label="设计模型" v-model="prefs.model" :disabled="active" @change="updateSelection"><option v-if="!modelInfo" :value="prefs.model" disabled>{{prefs.model||'选择模型'}} · 不可用</option><option v-for="m in modelOptions" :key="m.key" :value="m.key">{{m.label}}</option></select><span class="toolbar-divider"></span><select aria-label="思考强度" v-model="prefs.effort" :disabled="active" @change="updateSelection"><option v-for="e in efforts" :key="e" :value="e">{{effortLabel(e)}}</option></select><button v-if="active" class="stop-task" title="停止当前生成" @click="attempt(()=>api(`/projects/${selected}/interrupt`,{method:'POST'}))"><Square :size="12"/>停止</button><button class="chat-send" :title="active?'追加修改要求':'发送'" :disabled="!canSend||switching" @click="send"><LoaderCircle v-if="sending" class="spin" :size="17"/><ArrowUp v-else :size="19"/></button></div></div><div class="composer-foot"><span>{{selected?'独立会话 · 切换后后台继续':'全新独立对话 · 仅带入包装设计规则'}}<template v-if="selected"> · {{wsState==='connected'?'实时连接':'正在重连'}}</template></span><span>所有文件格式 · 单文件 50 MB · Enter 发送</span></div></div>
  </main>
  <aside class="resource-inspector"><div class="inspector-title"><h2>素材与交付</h2><button class="icon-button" title="关闭资料栏" @click="inspector=false"><X :size="16"/></button></div><section v-if="deliveries.bundles.length||deliveries.versions.length" class="delivery-downloads"><h3><Download :size="16"/>交付下载</h3><template v-if="latestBundle"><b>{{latestBundle.name}}</b><p>原生 AI {{latestBundle.ready}} / {{latestBundle.total}} 已验证</p><a class="primary" :href="fileUrl(latestBundle.path,true)"><Download :size="15"/>下载最新交付包</a><small>下载时自动加入已回传的 AI</small></template><template v-else><p>{{deliveries.versions.filter(v=>v.ready).length}} 份原生 AI 已验证</p><a class="primary" :href="`/api/projects/${selected}/package/${deliveries.versions[0].version}`"><Download :size="15"/>下载最新交付包</a></template><button class="text-button" @click="downloadsOpen=true">全部交付包与单独 AI <ChevronRight :size="13"/></button></section><div class="resource-preview"><button v-if="previewUrl" class="preview-thumb" title="放大预览" @click="previewOpen=true"><img :src="previewUrl" alt="当前包装稿"><Maximize2 :size="16"/></button><div v-else class="no-preview"><Package :size="36" :stroke-width="1"/><span>画稿将在这里实时更新</span></div><span v-if="state?.spec?.width_mm" class="preview-meta">展开 {{state.spec.width_mm}} × {{state.spec.height_mm}} mm · 出血 {{state.spec.bleed_mm}} mm</span><p v-if="state?.preview?.error" class="error-text">{{serviceText(state.preview.error)}}</p></div><div class="resource-switch"><button v-for="[key,label] in [['all','全部'],['source','素材'],['output','交付'],['history','历史']]" :class="{active:resource===key}" @click="resource=key">{{label}}</button></div><div class="resource-list"><p v-if="!fileList.length" class="resource-blank">把素材拖进对话框，<br>生成的文件会自动出现在这里。</p><div v-for="file in fileList" :key="file.path" class="resource-file"><span class="file-type">{{file.name.split('.').pop().slice(0,4).toUpperCase()}}</span><div><a :href="fileUrl(file.path,true)" :title="file.path">{{fileName(file)}}</a><small>{{size(file.size)}} · {{date(file.modified)}}</small><div class="file-actions"><a :href="fileUrl(file.path,true)">下载</a><button v-if="file.path.startsWith('source/')" @click="attachments.includes(file.path)||attachments.push(file.path)">加入对话</button><button v-if="resource==='history'" :disabled="active" @click="restore(file)">恢复</button></div></div></div></div><div class="delivery-card"><span class="eyebrow">DELIVERY TARGET</span><h3>三份 PDF + 一个原生 AI</h3><p>印刷画稿 · 尺寸参考 · 审阅稿<br>原生 AI 由独立转换器完成</p><button v-if="report" class="secondary-cw" @click="reportOpen=true"><FileText :size="15"/>查看交付与检查</button><button class="text-button" :disabled="!selected" @click="prompt='请检查当前稿件并通过工具导出三份 PDF，列出原生 AI 交付的真实状态。'">在对话中准备交付 <ChevronRight :size="13"/></button></div></aside>
  <input ref="fileInput" type="file" hidden multiple @change="e=>{uploadFiles([...e.target.files]);e.target.value=''}">
 </div>
 <div v-if="renameTarget" class="modal-backdrop" @click.self="!renameBusy&&(renameTarget=null)"><form class="modal rename-modal" role="dialog" aria-modal="true" aria-labelledby="rename-heading" @submit.prevent="saveRename" @keydown.esc.prevent="!renameBusy&&(renameTarget=null)"><div class="modal-title"><h2 id="rename-heading">重命名项目</h2><button type="button" class="icon-button" aria-label="关闭重命名" :disabled="renameBusy" @click="renameTarget=null"><X/></button></div><label>项目名称<input ref="renameInput" v-model="renameTitle" aria-label="项目名称" maxlength="100" :disabled="renameBusy" required></label><p class="settings-help">手动命名后会保留你的名称，不再自动覆盖。正在进行的设计会继续运行。</p><p v-if="renameError" class="error-text" role="alert">{{renameError}}</p><div class="settings-actions"><button type="button" class="text-button" :disabled="renameBusy" @click="renameTarget=null">取消</button><button class="primary" :disabled="renameBusy||!renameTitle.trim()">{{renameBusy?'保存中…':'保存名称'}}</button></div></form></div>
 <div v-if="settings" class="modal-backdrop" @click.self="settings=false"><form class="modal cw-settings" @submit.prevent="saveSettings"><div class="modal-title"><h2>设置与连接</h2><button type="button" class="icon-button" @click="settings=false"><X/></button></div><div class="status-card"><span><i class="status-dot" :class="{live:aiReady}"></i>{{aiReady?'基础服务已连接':'基础服务待连接'}}</span><button type="button" class="text-button" :disabled="anyActive" @click="attempt(async()=>{status=await api('/reconnect',{method:'POST'});notify('连接已刷新')})"><RefreshCw :size="14"/>重新连接</button></div><p v-if="status.error" class="error-text">{{serviceText(status.error)}}</p><ChatGPTAccounts :active="anyActive" @changed="value=>{status=value;normalizeEffort();notify('ChatGPT 账号已切换')}"/><ConverterSettings/><div class="model-catalog-heading"><h3>可用模型</h3><button type="button" class="text-button" :disabled="modelsLoading" @click="refreshModels"><RefreshCw :size="14" :class="{spin:modelsLoading}"/>刷新模型列表</button></div><p class="settings-help">显示当前账号返回的真实模型名称，选择后以同名模型执行。</p><ul class="model-catalog"><li v-for="m in modelOptions" :key="m.key"><code>{{m.key}}</code><span v-if="m.isDefault">服务推荐</span></li></ul><p v-if="!modelOptions.length" class="settings-help">尚未获取可用模型，请刷新列表。</p><p v-if="modelsError||status.models_error" class="error-text">{{modelsError||status.models_error}}</p><p v-if="status.models_refreshed" class="settings-help">更新于 {{formatTimestamp(status.models_refreshed)}} · 北京时间</p><h3>图像生成</h3><p class="settings-help">使用订阅内置生图工具，具体图像模型由基础服务管理。当前接口未开放 GPT Image 2.5 型号切换。</p><h3>自定义思考强度名称</h3><div class="alias-grid"><label v-for="(name,key) in effortNames" :key="key">{{name}}<input v-model="draft.effort_labels[key]" :aria-label="name+'显示名称'" :placeholder="name" maxlength="32"></label></div><p class="settings-help">与桌面版一致，只显示当前模型支持的强度；不开放 Ultra。名称按你的账号保存。</p><div class="settings-actions"><button type="button" class="text-button" @click="draft.effort_labels={}">恢复默认名称</button><button class="primary" :disabled="saving">{{saving?'保存中…':'保存设置'}}</button></div><button type="button" class="text-button logout" @click="attempt(logout)"><LogOut :size="14"/>退出工作台</button></form></div>
 <div v-if="previewOpen" class="modal-backdrop" @click.self="previewOpen=false"><div class="modal preview-modal"><div class="modal-title"><h2>当前包装稿</h2><button class="icon-button" @click="previewOpen=false"><X/></button></div><img :src="previewUrl" alt="包装稿大图"></div></div>
 <div v-if="reportOpen&&report" class="modal-backdrop" @click.self="reportOpen=false"><div class="modal"><div class="modal-title"><h2>交付与检查</h2><button class="icon-button" @click="reportOpen=false"><X/></button></div><p :class="report.status==='FAILED'?'error-text':'settings-help'">{{report.stale?'画稿已修改，请在对话中重新导出。':report.status==='FAILED'?'存在未通过的技术检查。':'已生成印刷候选文件。'}}</p><div v-for="d in report.deliverables||[]" class="delivery-line"><Check v-if="d.status==='generated'" :size="15"/><AlertCircle v-else :size="15"/><a v-if="d.file" :href="fileUrl(report.files[d.file],true)">{{d.file}}</a><span v-else>原生 AI · {{nativeStatus(d.status)}}</span></div><p v-if="nativeJob" class="settings-help">{{nativeJob.progress||nativeJob.error||nativeStatus(nativeJob.status)}}</p><p v-if="report.native_ai" class="settings-help">由 Illustrator 原生保存并回读；文字已转曲，原始 SVG 随包保留。</p><button v-if="!report.delivery_complete && !['queued','running'].includes(nativeJob?.status)" class="secondary-cw" @click="requestNative">提交或重试 AI 转换</button><div class="checks"><div v-for="c in report.checks"><Check v-if="c.passed" :size="15"/><AlertCircle v-else :size="15"/><span><b>{{c.name}}</b><small>{{c.detail}}</small></span></div></div><div class="print-note"><p v-for="w in report.warnings">{{w}}</p></div><a class="primary" :href="`/api/projects/${selected}/package/${report.version}`"><Download :size="15"/>下载交付包</a></div></div>
 <div v-if="downloadsOpen" class="modal-backdrop" @click.self="downloadsOpen=false"><div class="modal downloads-modal"><div class="modal-title"><h2>全部交付下载</h2><button class="icon-button" @click="downloadsOpen=false"><X/></button></div><p class="settings-help">转换结果会实时更新；下载包按每份 PDF 的版本补入原生 AI。对话文字中的进度保留为当时的记录。</p><section v-for="bundle in deliveries.bundles" :key="bundle.path" class="bundle-download"><h3>{{bundle.name}}</h3><p>原生 AI {{bundle.ready}} / {{bundle.total}} 已验证</p><a class="primary" :href="fileUrl(bundle.path,true)"><Download :size="15"/>下载此套最新交付包</a><details><summary>查看各套 AI 与 PDF（{{bundle.total}}）</summary><div v-for="part in bundle.parts" :key="part.label" class="delivery-part"><b>{{part.label}}</b><span>{{nativeStatus(part.status)}}</span><a v-if="part.native_path" :href="fileUrl(part.native_path,true)">下载原生 AI</a><a :href="`/api/projects/${selected}/package/${part.version}`">PDF + AI 单套包</a></div></details></section><details :open="!deliveries.bundles.length"><summary>导出版本记录（{{deliveries.versions.length}}）</summary><div v-for="v in deliveries.versions" :key="v.version" class="delivery-part"><b>{{v.version}}</b><span>{{v.ready?'AI 已验证':'AI 未完成'}}</span><a :href="`/api/projects/${selected}/package/${v.version}`">下载版本包</a><a v-if="v.native_path" :href="fileUrl(v.native_path,true)">单独下载 AI</a></div></details></div></div>
 <div v-if="toast" class="toast-message"><AlertCircle :size="16"/>{{toast}}<button class="icon-button" @click="toast=''"><X :size="15"/></button></div>
</template>

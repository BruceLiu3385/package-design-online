<script setup>
import {ref,onMounted,onBeforeUnmount} from 'vue'
const props=defineProps({active:Boolean}),emit=defineEmits(['changed'])
const visible=ref(false),data=ref({accounts:[]}),busy=ref(false),error=ref(''),label=ref(''),login=ref({status:'idle'})
let timer,loading=false,editing=false,lastLoaded=0,revision=0
async function api(path='',options={}){const res=await fetch('/api/chatgpt/accounts'+path,{...options,headers:{'Content-Type':'application/json','X-Studio-Request':'1'}});const result=await res.json();if(!res.ok){const e=new Error(typeof result.detail==='string'?result.detail:'请求失败');e.status=res.status;throw e}return result}
async function load(quiet=false){const current=++revision;try{const result=await api();if(current!==revision)return;data.value=result;login.value=result.can_manage?result.login||{status:'idle'}:{status:'idle'};visible.value=true;lastLoaded=Date.now()}catch(e){if(current===revision&&!quiet)error.value=e.message}}
async function act(fn){if(busy.value)return;busy.value=true;revision++;error.value='';try{await fn()}catch(e){error.value=e.message;await load(true)}finally{busy.value=false}}
async function add(){await act(async()=>{login.value=await api('/login',{method:'POST',body:JSON.stringify({label:label.value.trim()||'新 ChatGPT 账号'})})})}
async function reauthorize(row){await act(async()=>{login.value=await api('/'+row.id+'/reauthorize',{method:'POST'});await load(true);document.querySelector('.account-login')?.scrollIntoView({behavior:'smooth',block:'center'})})}
async function switchTo(row){await act(async()=>{const result=await api('/'+row.id+'/switch',{method:'POST'});data.value=result;emit('changed',result.studio_status)})}
async function refresh(){await act(async()=>{data.value=await api('/refresh',{method:'POST'})})}
async function rename(row){await act(async()=>{data.value=await api('/'+row.id,{method:'PUT',body:JSON.stringify({label:row.label})})})}
async function poll(){if(loading||busy.value||editing)return;loading=true;try{if(data.value.can_manage&&['pending','starting','verifying'].includes(login.value.status)){const current=revision,result=await api('/login');if(current!==revision)return;login.value=result;if(result.status==='completed')await load()}else if(Date.now()-lastLoaded>=15000)await load(true)}catch(e){error.value=e.message}finally{loading=false}}
const statusText=s=>({ready:'可使用',exhausted:'额度已用尽',unknown:'待验证',needs_login:'需要重新授权'}[s]||s)
const reset=t=>t?new Date(t*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'未知'
onMounted(()=>{load();timer=setInterval(poll,3000)});onBeforeUnmount(()=>clearInterval(timer))
</script>
<template>
 <section v-if="visible" class="account-settings">
  <div class="account-heading"><h3>ChatGPT 账号</h3><button type="button" class="text-button" :disabled="busy" @click="refresh">刷新额度</button></div>
  <p class="settings-help">{{data.can_manage?'授权账号由管理员管理。下方切换仅更改你自己的分配；其他使用者在管理页面单独指定。':'你只能使用管理员指定的 GPT 授权账号。需要更换时，请联系管理员；多个使用者共享同一授权时，共享该授权的订阅额度。'}}</p>
  <p v-if="data.switch_blocked||props.active" class="settings-help" role="status">当前有项目正在设计或导出，请等待全部完成后再切换。</p>
  <p v-if="!data.enabled" class="settings-help">服务器尚未启用账号管理。</p>
  <div v-for="row in data.accounts" :key="row.id" class="account-card" :class="{current:row.active}">
   <div class="account-row"><input v-if="data.can_manage" v-model="row.label" :aria-label="row.email_masked+'账号备注'" maxlength="50" :disabled="busy" @focus="editing=true" @blur="editing=false" @change="rename(row)"><span v-else class="account-label">{{row.label}}</span><b v-if="row.active">已分配</b><button v-else-if="data.can_manage" type="button" class="secondary-cw" :aria-label="'切换到 '+row.label" :disabled="busy||props.active||data.switch_blocked" @click="switchTo(row)">分配给自己</button></div>
   <p>{{row.email_masked}} · {{row.plan||'套餐待确认'}} · {{row.reauthorizing?'正在重新授权':statusText(row.status)}}</p>
   <div v-if="data.can_manage" class="account-reauthorize"><button type="button" class="secondary-cw" :class="{'needs-reauthorization':row.status==='needs_login'}" :aria-label="'重新授权 '+row.label" :disabled="busy||row.reauthorize_blocked||['pending','starting','verifying'].includes(login.status)" @click="reauthorize(row)">{{row.reauthorizing?'授权进行中':'重新授权'}}</button><span v-if="row.reauthorize_blocked">使用此授权的任务运行中</span><span v-else-if="row.status==='needs_login'">更新原授权，保留使用者分配</span></div>
   <div v-for="(w,i) in row.limits?.windows||[]" :key="i" class="account-quota"><span>{{w.minutes>=10080?'周额度':w.minutes>=1440?'周期额度':'短期额度'}}剩余 <b>{{w.remaining_percent}}%</b></span><span>{{reset(w.resets_at)}} 重置</span></div>
  </div>
  <template v-if="data.can_manage">
  <div v-if="data.enabled" class="account-add"><label>添加另一个账号<input v-model="label" placeholder="账号备注（例如：我的 Pro）" maxlength="50" :disabled="busy"></label><button type="button" class="secondary-cw" :disabled="busy||['pending','starting','verifying'].includes(login.status)" @click="add">通过 OpenAI 官方授权添加</button></div>
  <div v-if="login.status==='pending'" class="account-login"><b>{{login.target_account_id?'重新授权：'+login.label:'在 OpenAI 官方页面完成授权'}}</b><a :href="login.verification_url" target="_blank" rel="noopener noreferrer">打开官方授权页面 ↗</a><label>验证码<input :value="login.user_code" readonly aria-label="OpenAI 设备授权码" @focus="e=>e.target.select()"></label><p>{{login.target_account_id?'请登录此记录原来的 ChatGPT 账号，并选择原来的工作空间，再输入验证码。账号备注、使用者分配和历史记录会保留。':'请登录要添加的 ChatGPT 账号并输入验证码。此页面会自动等待授权结果。'}}</p><button type="button" class="text-button" :disabled="busy" @click="act(async()=>{login=await api('/login',{method:'DELETE'});await load()})">取消本次授权</button></div>
  <p v-if="login.status==='completed'" class="settings-help">{{login.target_account_id?'原账号已重新授权，使用者分配与历史保留。':'账号已添加并验证，请在使用者管理中指定给相应使用者。'}}</p>
  <p v-if="login.status==='verifying'" class="settings-help">授权已完成，正在验证账号与额度…</p>
  <p v-if="['failed','expired'].includes(login.status)" class="error-text">{{login.error||'授权已过期，请重新添加。'}}</p>
  </template>
  <p v-if="error" class="error-text" role="alert">{{error}}</p>
 </section>
</template>
<style scoped>
.account-label{font-size:13px;font-weight:600;min-width:0;flex:1;overflow-wrap:anywhere}
.account-reauthorize{display:flex;align-items:center;flex-wrap:wrap;gap:12px;margin-top:10px}.account-reauthorize span{font-size:11px;color:#839772}.account-reauthorize .needs-reauthorization{border-color:#8ba876;background:#e7efdf;color:#365f40}
.account-settings{margin:20px 0;padding:16px 0;border-top:1px solid #e1e7dd}.account-heading,.account-row{display:flex;align-items:center;justify-content:space-between;gap:12px}.account-heading h3{margin:8px 0}.account-card{padding:14px;margin:12px 0;border:1px solid #dfe5dc;border-radius:12px;background:#fafbf8}.account-card.current{border-color:#8fa681;background:#f0f5ea}.account-row input{font-size:13px;font-weight:600;min-width:80px;flex:1;max-width:65%;margin:0}.account-row b{font-size:12px;color:#4b6740}.account-card p{font-size:12px;margin:10px 0;color:#617357}.account-quota{display:flex;justify-content:space-between;gap:8px;font-size:11px;margin-top:6px;color:#718269}.account-add label{display:grid;gap:8px;font-size:12px;margin:18px 0 12px}.account-add input{width:100%;box-sizing:border-box}.account-login{background:#f0f5ea;border-radius:12px;padding:16px;margin-top:14px;display:grid;gap:10px;font-size:13px}.account-login label{display:grid;gap:6px}.account-login input{letter-spacing:.18em;font-size:20px;width:100%;box-sizing:border-box}.account-login p{font-size:12px;line-height:1.7;margin:0}.account-login a{color:#416437}
</style>

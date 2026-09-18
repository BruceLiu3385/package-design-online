<script setup>
import {ref,onMounted,onBeforeUnmount} from 'vue'
const props=defineProps({active:Boolean}),emit=defineEmits(['changed'])
const visible=ref(false),data=ref({accounts:[]}),busy=ref(false),error=ref(''),label=ref(''),login=ref({status:'idle'})
let timer,loading=false
async function api(path='',options={}){const res=await fetch('/api/chatgpt/accounts'+path,{...options,headers:{'Content-Type':'application/json','X-Studio-Request':'1'}});const result=await res.json();if(!res.ok){const e=new Error(typeof result.detail==='string'?result.detail:'请求失败');e.status=res.status;throw e}return result}
async function load(){try{data.value=await api();login.value=data.value.login||{status:'idle'};visible.value=true}catch(e){if(e.status!==403)error.value=e.message}}
async function act(fn){busy.value=true;error.value='';try{await fn()}catch(e){error.value=e.message}finally{busy.value=false}}
async function add(){await act(async()=>{login.value=await api('/login',{method:'POST',body:JSON.stringify({label:label.value.trim()||'新 ChatGPT 账号'})})})}
async function switchTo(row){await act(async()=>{const result=await api('/'+row.id+'/switch',{method:'POST'});data.value=result;emit('changed',result.studio_status)})}
async function refresh(){await act(async()=>{data.value=await api('/refresh',{method:'POST'})})}
async function rename(row){await act(async()=>{data.value=await api('/'+row.id,{method:'PUT',body:JSON.stringify({label:row.label})})})}
async function poll(){if(loading||!['pending','starting','verifying'].includes(login.value.status))return;loading=true;try{login.value=await api('/login');if(login.value.status==='completed')await load()}catch(e){error.value=e.message}finally{loading=false}}
const statusText=s=>({ready:'可使用',exhausted:'额度已用尽',unknown:'待验证',needs_login:'需要重新授权'}[s]||s)
const reset=t=>t?new Date(t*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'未知'
onMounted(()=>{load();timer=setInterval(poll,3000)});onBeforeUnmount(()=>clearInterval(timer))
</script>
<template>
 <section v-if="visible" class="account-settings">
  <div class="account-heading"><h3>ChatGPT 账号</h3><button type="button" class="text-button" :disabled="busy" @click="refresh">刷新额度</button></div>
  <p class="settings-help">选择服务器用于设计的账号。切换后项目和对话记录保留；正在设计或导出时请等待完成。</p>
  <p v-if="!data.enabled" class="settings-help">服务器尚未启用账号管理。</p>
  <div v-for="row in data.accounts" :key="row.id" class="account-card" :class="{current:row.active}">
   <div class="account-row"><input v-model="row.label" :aria-label="row.email_masked+'账号备注'" maxlength="50" :disabled="busy" @change="rename(row)"><b v-if="row.active">使用中</b><button v-else type="button" class="secondary-cw" :disabled="busy||props.active" @click="switchTo(row)">切换</button></div>
   <p>{{row.email_masked}} · {{row.plan||'套餐待确认'}} · {{statusText(row.status)}}</p>
   <div v-for="(w,i) in row.limits?.windows||[]" :key="i" class="account-quota"><span>{{w.minutes>=10080?'周额度':w.minutes>=1440?'周期额度':'短期额度'}}剩余 <b>{{w.remaining_percent}}%</b></span><span>{{reset(w.resets_at)}} 重置</span></div>
  </div>
  <div v-if="data.enabled" class="account-add"><label>添加另一个账号<input v-model="label" placeholder="账号备注（例如：我的 Pro）" maxlength="50" :disabled="busy"></label><button type="button" class="secondary-cw" :disabled="busy||['pending','starting','verifying'].includes(login.status)" @click="add">通过 OpenAI 官方授权添加</button></div>
  <div v-if="login.status==='pending'" class="account-login"><b>在 OpenAI 官方页面完成授权</b><a :href="login.verification_url" target="_blank" rel="noopener noreferrer">打开官方授权页面 ↗</a><label>验证码<input :value="login.user_code" readonly aria-label="OpenAI 设备授权码" @focus="e=>e.target.select()"></label><p>请登录要添加的 ChatGPT 账号并输入验证码。此页面会自动等待授权结果。</p><button type="button" class="text-button" :disabled="busy" @click="act(async()=>login=await api('/login',{method:'DELETE'}))">取消本次授权</button></div>
  <p v-if="login.status==='completed'" class="settings-help">账号已添加并验证，可在上方点击「切换」。</p>
  <p v-if="login.status==='verifying'" class="settings-help">授权已完成，正在验证账号与额度…</p>
  <p v-if="['failed','expired'].includes(login.status)" class="error-text">{{login.error||'授权已过期，请重新添加。'}}</p>
  <p v-if="error" class="error-text">{{error}}</p>
 </section>
</template>
<style scoped>
.account-settings{margin:20px 0;padding:16px 0;border-top:1px solid #e1e7dd}.account-heading,.account-row{display:flex;align-items:center;justify-content:space-between;gap:12px}.account-heading h3{margin:8px 0}.account-card{padding:14px;margin:12px 0;border:1px solid #dfe5dc;border-radius:12px;background:#fafbf8}.account-card.current{border-color:#8fa681;background:#f0f5ea}.account-row input{font-size:13px;font-weight:600;min-width:80px;flex:1;max-width:65%;margin:0}.account-row b{font-size:12px;color:#4b6740}.account-card p{font-size:12px;margin:10px 0;color:#617357}.account-quota{display:flex;justify-content:space-between;gap:8px;font-size:11px;margin-top:6px;color:#718269}.account-add label{display:grid;gap:8px;font-size:12px;margin:18px 0 12px}.account-add input{width:100%;box-sizing:border-box}.account-login{background:#f0f5ea;border-radius:12px;padding:16px;margin-top:14px;display:grid;gap:10px;font-size:13px}.account-login label{display:grid;gap:6px}.account-login input{letter-spacing:.18em;font-size:20px;width:100%;box-sizing:border-box}.account-login p{font-size:12px;line-height:1.7;margin:0}.account-login a{color:#416437}
</style>

<script setup>
import {ref,onMounted,onBeforeUnmount} from 'vue'
const devices=ref([]),code=ref(''),expires=ref(0),error=ref(''),busy=ref(false)
let timer
async function api(path,method='GET'){
 const response=await fetch('/api/converters'+path,{method,headers:{'X-Studio-Request':'1'}})
 const result=await response.json();if(!response.ok)throw new Error(result.detail||'连接失败');return result
}
async function refresh(){try{devices.value=(await api('')).devices}catch(e){error.value=e.message}}
async function pair(){busy.value=true;error.value='';try{const result=await api('/pairing','POST');code.value=result.code;expires.value=600}catch(e){error.value=e.message}finally{busy.value=false}}
async function revoke(device){busy.value=true;try{await api('/'+device.id,'DELETE');await refresh()}catch(e){error.value=e.message}finally{busy.value=false}}
async function copy(){try{await navigator.clipboard.writeText(code.value)}catch{error.value='请选中配对码手动复制。'}}
onMounted(()=>{refresh();let ticks=0;timer=setInterval(()=>{if(expires.value>0)expires.value--;else code.value='';if(++ticks%20===0)refresh()},1000)})
onBeforeUnmount(()=>clearInterval(timer))
</script>
<template>
 <section class="converter-settings">
  <h3>独立 AI 转换器</h3>
  <p class="settings-help">在装有 Illustrator 的 Windows 电脑运行转换器，领取线上任务并回传原生 AI。设备离线时，任务会保留在队列中。</p>
  <div class="converter-actions"><a class="secondary-cw" href="/api/converters/download">下载 Windows 转换器</a><button type="button" class="secondary-cw" :disabled="busy" @click="pair">生成一次性配对码</button></div>
  <div v-if="code" class="converter-code"><label>复制到转换器，{{Math.ceil(expires/60)}} 分钟内有效<input :value="code" readonly aria-label="转换器配对码" @focus="e=>e.target.select()"></label><button type="button" class="text-button" @click="copy">复制配对码</button></div>
  <p v-if="error" class="error-text">{{error}}</p>
  <div v-for="d in devices" :key="d.id" class="converter-device"><span><b>{{d.name}}</b><small>{{d.revoked?'已撤销':d.online?'在线':'离线'}}</small></span><button v-if="!d.revoked" type="button" class="text-button" :disabled="busy" @click="revoke(d)">撤销授权</button></div>
  <p v-if="!devices.length" class="settings-help">尚未配对设备。下载后填入配对码，点击「开始接单」。</p>
 </section>
</template>
<style scoped>
.converter-settings{margin:24px 0;padding:20px 0;border-top:1px solid #e1e7dd;border-bottom:1px solid #e1e7dd}.converter-actions{display:flex;gap:10px;flex-wrap:wrap}.converter-actions a{display:inline-flex;text-decoration:none}.converter-code{margin-top:16px;background:#f1f5ed;padding:14px;border-radius:10px}.converter-code label{display:grid;gap:8px;font-size:12px}.converter-code input{font-family:monospace;width:100%;box-sizing:border-box}.converter-device{display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:14px}.converter-device span{display:flex;gap:14px;align-items:center}.converter-device b{font-size:13px}.converter-device small{color:#718269}
</style>

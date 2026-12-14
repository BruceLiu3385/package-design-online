<script setup>
import {onMounted,onBeforeUnmount,ref} from 'vue'
import {Info,HardDrive,RefreshCw} from 'lucide-vue-next'
defineProps({user:Object})
const disk=ref(null),checkedAt=ref(null),loading=ref(false),failed=ref(false)
let timer,timeout,controller,mounted=false
function bytes(value){const index=Math.min(4,Math.floor(Math.log(Math.max(1,value))/Math.log(1024)));return(value/1024**index).toFixed(index>0?2:0)+' '+['B','KiB','MiB','GiB','TiB'][index]}
function time(value){return new Date(value*1000).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'})}
async function refresh(){
 if(!mounted||loading.value||document.visibilityState==='hidden')return
 loading.value=true;controller=new AbortController();timeout=setTimeout(()=>controller?.abort(),8000)
 try{
  const response=await fetch('/api/storage',{credentials:'same-origin',cache:'no-store',signal:controller.signal})
  if(!response.ok)throw Error('unavailable')
  const result=await response.json(),value=result.disk
  if(!value||![value.freeBytes,value.totalBytes].every(v=>typeof v==='number'&&Number.isFinite(v))||value.totalBytes<=0||value.freeBytes<0||value.freeBytes>value.totalBytes||!Number.isFinite(result.checkedAt)||result.checkedAt<=0)throw Error('invalid response')
  if(mounted){disk.value=value;checkedAt.value=result.checkedAt;failed.value=false}
 }catch{if(mounted)failed.value=true}
 finally{clearTimeout(timeout);if(mounted)loading.value=false;controller=null}
}
onMounted(()=>{mounted=true;refresh();timer=setInterval(refresh,180000);document.addEventListener('visibilitychange',refresh);window.addEventListener('focus',refresh);window.addEventListener('online',refresh)})
onBeforeUnmount(()=>{mounted=false;clearInterval(timer);clearTimeout(timeout);controller?.abort();document.removeEventListener('visibilitychange',refresh);window.removeEventListener('focus',refresh);window.removeEventListener('online',refresh)})
</script>

<template>
 <div class="retention-notice" role="note" aria-label="历史数据保留提示">
  <div class="server-storage" :class="{'storage-low':disk&&disk.freeBytes/disk.totalBytes<.1}" role="group" aria-label="服务器存储空间">
   <div class="storage-value"><HardDrive :size="15" aria-hidden="true"/><span>服务器可用空间</span><strong>{{disk?bytes(disk.freeBytes):failed?'暂不可用':'读取中…'}}</strong><small v-if="disk">/ 共 {{bytes(disk.totalBytes)}}</small></div>
   <div class="storage-actions"><small>{{failed?(disk?'更新失败，当前为上次数据':'读取失败，稍后自动重试'):checkedAt?'每 3 分钟更新 · '+time(checkedAt)+' 北京时间':'每 3 分钟自动更新'}}</small><button type="button" :disabled="loading" aria-label="刷新服务器空间" title="刷新服务器可用空间" @click="refresh"><RefreshCw :size="12" :class="{spin:loading}"/>刷新</button></div>
  </div>
  <div class="retention-copy"><Info :size="15" aria-hidden="true"/><p><strong>历史数据提示：</strong>管理员可按保留数量清理较早的项目（包装与生图合并计算），相关会话和文件删除后无法恢复。重要内容请及时下载保存。<a v-if="user?.role==='admin'" href="/admin/#storage" target="_blank" rel="noopener">存储与数据清理 ↗</a></p></div>
 </div>
</template>

<style scoped>
.retention-notice{max-width:900px;margin:0 auto 10px;padding:9px 11px;border:1px solid #dde5d3;border-radius:8px;background:#f2f5eb;color:#617855;font-size:11px;line-height:1.7;text-align:left}
.retention-copy{display:flex;align-items:flex-start;gap:7px}
.retention-copy>svg{flex-shrink:0;margin-top:2px}
.retention-notice p{margin:0;min-width:0;overflow-wrap:anywhere}
.retention-notice strong{font-weight:600}
.retention-notice a{display:inline-block;margin-left:7px;color:#355d43;text-decoration:underline;text-underline-offset:3px}
.server-storage{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:4px 12px;padding-bottom:7px;margin-bottom:7px;border-bottom:1px solid #dde5d3}
.storage-value,.storage-actions{display:flex;align-items:center;flex-wrap:wrap;gap:5px}
.storage-value strong{color:#355d43;font-size:13px;font-variant-numeric:tabular-nums}
.storage-value small,.storage-actions small{font-size:10px;color:#738567}
.storage-actions button{padding:2px 4px;gap:4px;font-size:10px;border-radius:4px}
.storage-actions button:hover:not(:disabled){background:#e6ecdc}
.storage-low .storage-value strong{color:#a65f2b}
@media(max-width:620px){.retention-notice{font-size:11px;padding:8px 9px;margin-bottom:8px}.retention-copy{gap:6px}.server-storage{gap:3px}.storage-actions{width:100%;justify-content:space-between}}
</style>

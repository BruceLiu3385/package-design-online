<script setup>
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {HardDrive,Trash2,ScanLine,LoaderCircle,RefreshCw,ShieldCheck,AlertTriangle,CheckCircle2,Clock3,History} from 'lucide-vue-next'
import './storage.css'

const props=defineProps({api:{type:Function,required:true}})
const emit=defineEmits(['cleaned'])
const data=ref(null),keepCount=ref('10'),preview=ref(null),acknowledged=ref(false),job=ref(null),error=ref('')
const refreshing=ref(false),previewing=ref(false),starting=ref(false),now=ref(Date.now()),jobPanel=ref(null)
let mounted=false,timer,polling=false,scanRevision=0,notifiedJob=null
const countFields=[['packagingProjects','包装项目'],['imageProjects','图片项目'],['messages','对话消息'],['reports','交付报告'],['images','图片'],['tools','工具记录'],['files','文件']]
const statusNames={queued:'等待开始',running:'正在清理',completed:'清理完成',partial:'部分完成',failed:'清理失败',interrupted:'清理已中断'}
const phaseNames={queued:'准备清理',preparing:'核对任务状态',planning:'核对清理范围',scanning:'扫描历史数据',deleting:'删除旧数据',files:'回收文件空间',database:'清理对话与报告',compacting:'回收数据库空间',verifying:'核验清理结果',completed:'清理完成'}
const number=value=>new Intl.NumberFormat('zh-CN').format(Math.max(0,Number(value)||0))
function bytes(value){const n=Math.max(0,Number(value)||0);if(n<1024)return number(n)+' B';const i=Math.min(4,Math.floor(Math.log(n)/Math.log(1024)));return(n/1024**i).toFixed(i===1?0:2)+' '+['B','KiB','MiB','GiB','TiB'][i]}
function milliseconds(value){if(typeof value==='number')return value<1e12?value*1000:value;if(typeof value==='string'&&/^\d+(\.\d+)?$/.test(value))return milliseconds(Number(value));return new Date(value).getTime()}
function date(value){if(!value)return '—';const stamp=milliseconds(value);return Number.isFinite(stamp)?new Date(stamp).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}):'—'}
function active(value){return Boolean(value&&['queued','running'].includes(value.status))}
function projectCount(counts){return(Number(counts?.packagingProjects)||0)+(Number(counts?.imageProjects)||0)}
function diskPercent(disk){return disk?.totalBytes?Math.min(100,Math.max(0,Number(disk.usedBytes??disk.totalBytes-disk.freeBytes)/disk.totalBytes*100)):0}
const working=computed(()=>active(job.value))
const countValue=computed(()=>Number(keepCount.value))
const validCount=computed(()=>/^\d+$/.test(String(keepCount.value))&&Number.isInteger(countValue.value)&&countValue.value>=1&&countValue.value<=10000)
const previewExpired=computed(()=>Boolean(preview.value?.expiresAt&&milliseconds(preview.value.expiresAt)<=now.value))
const ready=computed(()=>Boolean(preview.value&&preview.value.keepCount===countValue.value&&!previewExpired.value))
const hasOldData=computed(()=>Boolean(projectCount(preview.value?.counts)||Number(preview.value?.counts?.files)||Number(preview.value?.estimatedBytes)))
const progressTotal=computed(()=>Math.max(0,Number(job.value?.progress?.total)||0))
const progressDone=computed(()=>Math.max(0,Number(job.value?.progress?.completed)||0))
const progressPercent=computed(()=>progressTotal.value?Math.min(100,Math.round(progressDone.value/progressTotal.value*100)):job.value?.status==='completed'?100:0)
watch(keepCount,()=>{scanRevision++;preview.value=null;acknowledged.value=false})
async function refresh(){
 if(refreshing.value)return
 refreshing.value=true
 try{const result=await props.api('/admin/storage');if(!mounted)return;data.value=result;if(result.activeJob)job.value=result.activeJob;else if(!job.value)job.value=result.history?.[0]||null;else{const current=result.history?.find(item=>item.id===job.value.id);if(current)job.value=current}error.value='';return result}
 catch(e){if(mounted)error.value=e.message||'存储状态读取失败，请重试。'}
 finally{if(mounted)refreshing.value=false}
}
async function scan(){
 if(!validCount.value||working.value||starting.value||previewing.value)return
 const value=countValue.value,revision=++scanRevision
 previewing.value=true;preview.value=null;acknowledged.value=false;error.value=''
 try{const result=await props.api('/admin/storage/preview',{method:'POST',body:JSON.stringify({keepCount:value})});if(mounted&&revision===scanRevision&&countValue.value===value){preview.value=result;now.value=Date.now()}}
 catch(e){if(mounted)error.value=e.message||'清理范围预览失败，请重试。'}
 finally{if(mounted)previewing.value=false}
}
async function clean(){
 if(!ready.value||!acknowledged.value||!hasOldData.value||working.value||starting.value||previewing.value)return
 starting.value=true;error.value=''
 try{const result=await props.api('/admin/storage/cleanup',{method:'POST',body:JSON.stringify({keepCount:countValue.value,previewToken:preview.value.previewToken})});if(!mounted)return;job.value=result.job;preview.value=null;acknowledged.value=false;if(!active(result.job)){await finish(result.job)}setTimeout(()=>{if(mounted)jobPanel.value?.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'nearest'})},0)}
 catch(e){if(mounted){preview.value=null;acknowledged.value=false;await refresh();if(mounted)error.value=e.message||'清理未能启动，请重新预览。'}}
 finally{if(mounted)starting.value=false}
}
async function finish(value){if(notifiedJob!==value.id){notifiedJob=value.id;preview.value=null;acknowledged.value=false;emit('cleaned',value)}await refresh()}
async function poll(){
 now.value=Date.now()
 if(!mounted||!working.value||polling)return
 polling=true;const id=job.value.id
 try{const result=await props.api('/admin/storage/jobs/'+encodeURIComponent(id));if(!mounted||job.value?.id!==id)return;job.value=result.job;error.value='';if(!active(result.job))await finish(result.job)}
 catch(e){if(mounted)error.value='进度读取暂时失败：'+(e.message||'网络异常')+'。正在自动重试；关闭页面不会停止清理。'}
 finally{polling=false}
}
onMounted(async()=>{mounted=true;timer=setInterval(poll,2000);const result=await refresh();if(mounted&&result&&keepCount.value==='10'&&!preview.value)keepCount.value=String(result.activeJob?.keepCount||result.defaultKeepCount||10)})
onBeforeUnmount(()=>{mounted=false;scanRevision++;clearInterval(timer)})
defineExpose({refresh})
</script>

<template>
 <div class="admin-storage" aria-label="管理员数据清理">
  <div class="storage-head"><div><span class="storage-eyebrow"><ShieldCheck :size="13"/>管理员专属</span><h2>释放服务器空间</h2><p>保留每位使用者最近的完整项目，清理更早的内容，并保留累计使用数量。</p></div><button class="admin-secondary" aria-label="刷新存储状态" :disabled="refreshing" @click="refresh"><LoaderCircle v-if="refreshing" class="spin" :size="14"/><RefreshCw v-else :size="14"/>刷新</button></div>
  <p v-if="error" class="storage-error" role="alert"><AlertTriangle :size="16"/><span>{{error}}</span></p>
  <div v-if="!data&&!error" class="storage-loading"><LoaderCircle class="spin" :size="18"/>正在读取服务器存储状态…</div>
  <template v-if="data">
   <section v-if="data.disk" class="storage-disk" :class="{'low-space':diskPercent(data.disk)>=90}" aria-label="当前服务器磁盘"><div><span><HardDrive :size="17"/>当前磁盘</span><strong>可用 {{bytes(data.disk.freeBytes)}}</strong></div><div class="storage-disk-track" role="meter" aria-label="当前磁盘已用比例" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="Math.round(diskPercent(data.disk))"><span :style="{width:diskPercent(data.disk)+'%'}"/></div><p>已用 {{bytes(data.disk.usedBytes??data.disk.totalBytes-data.disk.freeBytes)}} / {{bytes(data.disk.totalBytes)}}<span>{{diskPercent(data.disk).toFixed(1)}}% 已用</span></p></section>
   <section class="storage-settings" aria-labelledby="storage-policy-title"><div class="storage-section-title"><Trash2 :size="17"/><h3 id="storage-policy-title">清理超出保留数量的旧项目</h3></div>
    <form @submit.prevent="scan"><label for="storage-retention-count">每位使用者保留最近</label><input id="storage-retention-count" v-model="keepCount" type="number" inputmode="numeric" min="1" max="10000" step="1" aria-describedby="storage-count-help" :disabled="working||starting||previewing"><span>个对话项目</span><button class="admin-secondary" :disabled="!validCount||working||starting||previewing"><LoaderCircle v-if="previewing" class="spin" :size="14"/><ScanLine v-else :size="14"/>预览清理范围</button></form>
    <p id="storage-count-help" class="storage-help">包装制作与生图项目合并，按最后活动时间从近到远排序；每位使用者保留最近 {{validCount?number(countValue):'N'}} 个完整项目，项目内的全部对话和文件一并保留。其余旧项目及关联内容一并清除；执行中的项目会跳过。数量范围为 1–10000。</p>
    <div class="storage-scope"><span>清理范围：旧项目中的对话、包装交付与报告、图片、附件、工具记录、原始 AI 会话及相关缓存、副本与备份。</span><span>保留：使用者账号、GPT 授权、账号分配，以及按使用者汇总的累计数量。</span><span>保留项目内的内容不会裁剪，单个大型项目仍可能占用较多空间。</span></div>
    <div v-if="preview" class="storage-preview"><div class="storage-preview-head"><strong>{{projectCount(preview.counts)?'待清理 '+number(projectCount(preview.counts))+' 个项目':hasOldData?'待清理历史文件与副本':'没有需要清理的数据'}}</strong><span>预计回收 {{bytes(preview.estimatedBytes)}}</span></div><p class="storage-help">每位使用者保留最近 {{number(preview.keepCount)}} 个完整项目 · 预览有效至 {{date(preview.expiresAt)}}（北京时间）</p><div class="storage-counts"><div v-for="[key,label] in countFields" :key="key"><span>{{label}}</span><strong>{{number(preview.counts?.[key])}}</strong></div></div><p v-if="preview.skippedActiveProjects>0" class="storage-protected"><ShieldCheck :size="13"/>已排除 {{number(preview.skippedActiveProjects)}} 个执行中的项目。</p><p class="storage-help">预计回收量来自本次扫描，实际释放空间以清理后的磁盘状态为准。</p></div>
    <div class="storage-destructive-note"><AlertTriangle :size="16"/><p>清理会永久删除旧内容，管理员也无法再查看或恢复。仅保留汇总数量，不保留旧标题或具体对话。</p></div>
    <label v-if="ready&&hasOldData" class="storage-acknowledgement"><input v-model="acknowledged" type="checkbox" :disabled="working||starting" aria-label="我已确认永久删除旧数据"><span>我已核对以上范围，确认永久删除超出保留数量的旧数据。</span></label>
    <div class="storage-clean-actions"><span>{{previewExpired?'预览已过期，请重新预览。':!preview?'先预览范围，再确认清除。':!hasOldData?'当前范围内没有需要清理的数据。':!acknowledged?'核对范围并勾选确认后，才可开始清理。':'确认后点击即开始清理。'}}</span><button class="storage-clean-button" :disabled="!ready||!acknowledged||!hasOldData||working||starting||previewing" @click="clean"><LoaderCircle v-if="starting" class="spin" :size="15"/><Trash2 v-else :size="15"/>清除旧数据</button></div>
    <p class="storage-manual-note"><Clock3 :size="12"/>此面板按点击执行。修改保留数量不会自动清理，也不会安排定期任务。</p>
   </section>
   <section v-if="job" ref="jobPanel" class="storage-job" :class="'status-'+job.status" aria-labelledby="storage-job-title"><div class="storage-job-head"><div><LoaderCircle v-if="working" class="spin" :size="18"/><CheckCircle2 v-else-if="job.status==='completed'" :size="18"/><AlertTriangle v-else :size="18"/><h3 id="storage-job-title">{{statusNames[job.status]||'清理任务'}}</h3></div><span>{{date(job.createdAt)}}（北京时间）</span></div><p class="storage-job-phase" role="status">{{phaseNames[job.phase]||job.phase||statusNames[job.status]}}{{working?' · 离开页面后仍会继续执行，再次进入可查看进度':''}}</p><div class="storage-progress" :class="{indeterminate:working&&!progressTotal}" role="progressbar" aria-label="旧数据清理进度" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="progressTotal||!working?progressPercent:undefined"><span :style="{width:(working&&!progressTotal?35:progressPercent)+'%'}"/></div><div class="storage-progress-caption"><span>{{progressTotal?number(progressDone)+' / '+number(progressTotal)+' 个项目':working?'正在核对清理范围…':'已完成本次处理'}}</span><strong>{{progressTotal||!working?progressPercent+'%':''}}</strong></div><div class="storage-job-result"><span>已清理项目 <strong>{{number(projectCount(job.deleted))}}</strong></span><span>已删除文件 <strong>{{number(job.deleted?.files)}}</strong></span><span>已回收文件 <strong>{{bytes(job.deleted?.bytes)}}</strong></span></div><p v-if="job.skippedActiveProjects>0" class="storage-protected">已跳过 {{number(job.skippedActiveProjects)}} 个执行中的项目。</p><p v-if="job.error" class="storage-error" role="alert">{{job.error}}</p><div v-if="job.events?.length" class="storage-events" role="log" aria-label="清理进度日志" aria-live="polite" aria-relevant="additions"><p v-for="(event,i) in job.events.slice(-12)" :key="event.time+':'+i"><time>{{date(event.time)}}</time><span>{{event.message}}</span></p></div><div v-if="job.diskAfter" class="storage-disk-comparison"><div><small>清理前可用</small><strong>{{bytes(job.diskBefore?.freeBytes)}}</strong></div><div><small>清理后可用</small><strong>{{bytes(job.diskAfter.freeBytes)}}</strong></div><div><small>实际增加可用空间</small><strong>{{bytes(Math.max(0,job.diskAfter.freeBytes-(job.diskBefore?.freeBytes||0)))}}</strong></div></div></section>
   <section class="storage-statistics" aria-labelledby="storage-counts-title"><div class="storage-section-title"><History :size="17"/><h3 id="storage-counts-title">使用者累计使用数量</h3></div><p class="storage-help">累计使用量 = 仍保留 + 已清理。每列大字为累计量，下方列出保留与清理数量；已删除内容不提供查看入口。</p><div class="storage-table-wrap" tabindex="0" aria-label="使用者累计使用数量表格"><table><thead><tr><th>使用者</th><th v-for="[key,label] in countFields" :key="key">{{label}}</th><th>累计清理体积</th><th>最近清理</th></tr></thead><tbody><tr v-for="user in data.users" :key="user.userId"><th scope="row"><strong>{{user.username}}</strong></th><td v-for="[key] in countFields" :key="key" class="storage-usage-count"><strong>{{number(user.total?.[key]??((user.retained?.[key]||0)+(user.deleted?.[key]||0)))}}</strong><small>保留 {{number(user.retained?.[key])}}<br>清理 {{number(user.deleted?.[key])}}</small></td><td>{{bytes(user.deleted?.bytes)}}</td><td class="storage-table-date">{{date(user.lastCleanupAt)}}</td></tr><tr v-if="!data.users?.length"><td :colspan="countFields.length+3" class="storage-empty">尚无使用者统计。</td></tr></tbody></table></div></section>
   <section v-if="data.history?.length" class="storage-history" aria-labelledby="storage-history-title"><div class="storage-section-title"><Clock3 :size="17"/><h3 id="storage-history-title">最近清理任务</h3></div><div class="storage-table-wrap" tabindex="0" aria-label="最近清理任务表格"><table><thead><tr><th>执行时间（北京时间）</th><th>每人保留项目</th><th>清理项目</th><th>回收文件空间</th><th>结果</th></tr></thead><tbody><tr v-for="item in data.history.slice(0,20)" :key="item.id"><td>{{date(item.createdAt)}}</td><td>{{item.keepCount?number(item.keepCount)+' 个':'—'}}</td><td>{{number(projectCount(item.deleted))}}</td><td>{{bytes(item.deleted?.bytes)}}</td><td><span class="storage-history-status" :class="'status-'+item.status">{{statusNames[item.status]||item.status}}</span></td></tr></tbody></table></div></section>
  </template>
 </div>
</template>

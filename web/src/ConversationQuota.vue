<script setup>
import {computed} from 'vue'
import {RefreshCw} from 'lucide-vue-next'
import {formatTimestamp, quotaWindows} from './conversation-meta.js'
const props = defineProps({status: Object, model: String, loading: Boolean, error: String})
defineEmits(['refresh'])
const windows = computed(() => quotaWindows(props.status?.limits, props.model))
const updated = computed(() => props.status?.limits_refreshed)
</script>

<template>
  <section class="conversation-quota" aria-label="基础服务剩余额度">
    <div class="quota-heading">
      <strong>剩余额度 <span>当前模型 · 账号额度</span></strong>
      <button type="button" :disabled="loading" aria-label="刷新剩余额度" @click="$emit('refresh')">
        <RefreshCw :size="12" :class="{spin:loading}"/>{{loading?'刷新中':'刷新'}}
      </button>
    </div>
    <div v-if="windows.length" class="quota-windows">
      <div v-for="w in windows" :key="w.key" class="quota-window" :class="{low:w.remaining!==null&&w.remaining<=20}">
        <div class="quota-value"><span>{{w.label}}</span><b>{{w.percent}}</b></div>
        <div v-if="w.remaining!==null" class="quota-track" role="progressbar" :aria-label="w.label+'剩余'" :aria-valuenow="w.remaining" aria-valuemin="0" aria-valuemax="100"><i :style="{width:w.remaining+'%'}"></i></div>
        <small>{{w.resetsAt?formatTimestamp(w.resetsAt)+' 重置':'重置时间暂无数据'}}</small>
      </div>
    </div>
    <p v-else class="quota-empty">{{loading?'正在读取额度…':'暂无额度数据'}}</p>
    <div class="quota-footnote">
      <span v-if="error" role="status">刷新失败{{windows.length?'，显示上次数据':''}}，请重试</span>
      <span v-else-if="!status?.connected">基础服务未连接{{windows.length?'，显示上次数据':''}}</span>
      <span v-else>{{updated?'更新于 '+formatTimestamp(updated):'每分钟自动更新'}}</span>
      <span>北京时间</span>
    </div>
  </section>
</template>

<style scoped>
.conversation-quota{min-width:0;margin:10px 0 0;padding:10px;border:1px solid #dfe7d6;border-radius:10px;background:#f4f7ed;color:#617653}
.quota-heading,.quota-value,.quota-footnote{display:flex;align-items:center;justify-content:space-between;gap:10px}
.quota-heading strong{font-size:11px;font-weight:600}.quota-heading strong span{display:block;margin-top:3px;font-size:9px;font-weight:400;color:#748566}
.quota-heading button{display:flex;align-items:center;gap:5px;font-size:10px;color:#617653;padding:2px}.quota-heading button:disabled{opacity:.6;cursor:wait}
.quota-windows{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;margin-top:10px}
.quota-value{font-size:11px}.quota-value b{font-size:13px;font-variant-numeric:tabular-nums;color:#365b40}
.quota-track{height:4px;border-radius:4px;background:#e0e8d7;overflow:hidden;margin:5px 0}.quota-track i{display:block;height:100%;background:#6b9160;border-radius:inherit;transition:width .25s}
.quota-window small{display:block;font-size:9px;line-height:1.6;color:#718261;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.quota-window.low b{color:#96601f}.quota-window.low .quota-track i{background:#b17d36}
.quota-footnote{flex-direction:column;align-items:flex-start;gap:3px;font-size:9px;line-height:1.6;color:#78876d;margin-top:8px;overflow-wrap:anywhere}.quota-empty{font-size:11px;margin:8px 0 0}
@media(prefers-reduced-motion:reduce){.quota-track i{transition:none}}
</style>

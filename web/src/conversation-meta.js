// Server timestamps are Unix seconds. Use one explicit timezone on every device.
export const conversationTimeZone = 'Asia/Shanghai'
const formatter = new Intl.DateTimeFormat('en-GB', {
  timeZone: conversationTimeZone, year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
export function timestampISO(seconds) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds <= 0) return null
  const date = new Date(seconds * 1000)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}
export function formatTimestamp(seconds) {
  const iso = timestampISO(seconds)
  if (!iso) return '时间未记录'
  const p = Object.fromEntries(formatter.formatToParts(new Date(iso)).map(p => [p.type, p.value]))
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}:${p.second}`
}
export function quotaBucket(limits, model = '') {
  const id = model.toLowerCase().includes('spark') ? 'codex_bengalfox' : 'codex'
  const buckets = limits?.rateLimitsByLimitId
  if (buckets && Object.keys(buckets).length) return buckets[id] ?? null
  const legacy = limits?.rateLimits
  // A legacy response without an id describes the ordinary model pool only.
  return legacy && (legacy.limitId ? legacy.limitId === id : id === 'codex') ? legacy : null
}
function windowLabel(minutes, key) {
  if (typeof minutes !== 'number' || !Number.isFinite(minutes) || minutes <= 0) return key === 'primary' ? '主要周期' : '次要周期'
  if (minutes === 10080) return '每周额度'
  if (minutes % 1440 === 0) return `${minutes / 1440} 天额度`
  if (minutes % 60 === 0) return `${minutes / 60} 小时额度`
  return `${minutes} 分钟额度`
}
export function quotaWindows(limits, model) {
  const bucket = quotaBucket(limits, model)
  if (!bucket) return []
  return ['primary', 'secondary'].filter(key => bucket[key] != null).map(key => {
    const w = bucket[key]
    const remaining = typeof w.usedPercent === 'number' && Number.isFinite(w.usedPercent)
      ? Math.max(0, Math.min(100, 100 - w.usedPercent)) : null
    return {key, label: windowLabel(w.windowDurationMins, key), remaining,
      percent: remaining === null ? '暂无数据' : `${Number(remaining.toFixed(1))}%`,
      resetsAt: timestampISO(w.resetsAt) ? w.resetsAt : null}
  })
}

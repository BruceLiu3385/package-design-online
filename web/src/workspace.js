export function projectFile(value, pid) {
  if (!pid || typeof value !== 'string') return null
  let path
  try { path = decodeURIComponent(value) } catch { return null }
  const prefix = `/var/lib/ai-packaging-studio/projects/${pid}/`
  if (path.startsWith(prefix)) path = path.slice(prefix.length)
  path = path.replace(/^\.\//, '')
  if (!/^(source|design|output|preview|history|profiles)\//.test(path)) return null
  if (/[\\\x00-\x1f?#]/.test(path) || path.split('/').some(p => p === '..' || p === '.')) return null
  return path
}

export function draftFor(drafts, id) {
  const key = id || '__new__'
  if (!drafts[key]) drafts[key] = {text: '', attachments: [], sending: false, uploading: false, scroll: 0, follow: true}
  return drafts[key]
}

export function clearSubmitted(draft, text, attachments) {
  // A slow send from project A must not clear a newer draft or project B.
  if (draft.text === text) draft.text = ''
  draft.attachments = draft.attachments.filter(a => !attachments.includes(a))
}

export function mergeProjectName(current, incoming) {
  if (!current || current.id !== incoming.id || (incoming.title_revision || 0) >= (current.title_revision || 0)) return incoming
  return {...incoming, title: current.title, title_mode: current.title_mode, title_revision: current.title_revision}
}

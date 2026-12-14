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

export function freshProjectDraft(drafts) {
  delete drafts.__new__
  return draftFor(drafts, null)
}

const creatingProjects = new WeakMap()
export function createProjectForDraft(drafts, original, create) {
  // Uploads and sends for one draft share a creation request. A late response
  // belongs to that draft even if the user has already opened a new project.
  if (!creatingProjects.has(original)) {
    const pending = Promise.resolve().then(create).then(project => {
      drafts[project.id] = original
      if (drafts.__new__ === original) freshProjectDraft(drafts)
      return project
    }).catch(error => {
      creatingProjects.delete(original)
      throw error
    })
    creatingProjects.set(original, pending)
  }
  return creatingProjects.get(original)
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

// Old releases stored two notifications for the same terminal error. Collapse
// adjacent duplicates in the view only; keep the original database untouched.
export function conversationMessages(messages = []) {
  const result = []
  for (const message of messages) {
    const previous = result.at(-1)
    const delta = message.created - previous?.created
    if (message.role === 'event' && message.status === 'failed' && previous?.role === 'event' &&
        previous.status === 'failed' && previous.text === message.text &&
        typeof message.created === 'number' && typeof previous.created === 'number' && delta >= 0 && delta < 2 &&
        !message.detail && !previous.detail) continue
    result.push(message)
  }
  return result
}

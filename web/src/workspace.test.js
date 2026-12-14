import {test} from 'node:test'
import assert from 'node:assert/strict'
import {projectFile, draftFor, freshProjectDraft, createProjectForDraft, clearSubmitted, mergeProjectName} from './workspace.js'
import {reactive, computed} from 'vue'
test('absolute current-project links and Chinese names resolve, traversal and other projects do not', () => {
  assert.equal(projectFile('/var/lib/ai-packaging-studio/projects/abc/design/总览.png', 'abc'), 'design/总览.png')
  assert.equal(projectFile('./output/%E4%BA%A4%E4%BB%98.zip', 'abc'), 'output/交付.zip')
  for (const url of ['/var/lib/ai-packaging-studio/projects/other/output/a.zip', 'output/%2e%2e/secret', 'output/a\\..\\secret', 'javascript:alert(1)', 'https://other/output/a.zip']) assert.equal(projectFile(url, 'abc'), null)
})
test('project switch and delayed send preserve independent drafts and attachments', () => {
  const drafts = {}; const a = draftFor(drafts, 'a'); a.text = 'first'; a.attachments = ['source/one']
  const b = draftFor(drafts, 'b'); b.text = 'second'; b.attachments = ['source/two']
  a.text = 'new requirement'; a.attachments.push('source/three')
  clearSubmitted(a, 'first', ['source/one'])
  assert.equal(draftFor(drafts, 'a').text, 'new requirement'); assert.deepEqual(a.attachments, ['source/three'])
  assert.equal(b.text, 'second'); assert.deepEqual(b.attachments, ['source/two'])
})

test('explicit new project starts blank without changing existing project drafts', () => {
  const drafts=reactive({}),existing=draftFor(drafts,'existing'),old=draftFor(drafts,null)
  existing.text='saved requirement';existing.attachments=['source/existing.pdf']
  old.text='abandoned product';old.attachments=['source/old.pdf']
  const fresh=freshProjectDraft(drafts)
  assert.notEqual(old,fresh);assert.equal(fresh.text,'');assert.deepEqual(fresh.attachments,[])
  assert.equal(existing.text,'saved requirement');assert.deepEqual(existing.attachments,['source/existing.pdf'])
})

test('slow creation and upload cannot replace a newer empty-project draft', async () => {
  const drafts=reactive({}),a=draftFor(drafts,null);a.text='PRODUCT_A'
  let finish,calls=0
  const create=()=>{calls++;return new Promise(resolve=>{finish=resolve})}
  const first=createProjectForDraft(drafts,a,create),second=createProjectForDraft(drafts,a,create)
  await Promise.resolve()
  const b=freshProjectDraft(drafts);b.text='PRODUCT_B';b.attachments=['source/b.pdf']
  finish({id:'project-a'})
  assert.equal((await first).id,'project-a');assert.equal((await second).id,'project-a');assert.equal(calls,1)
  a.attachments.push('source/a.pdf');clearSubmitted(a,'PRODUCT_A',[])
  assert.equal(draftFor(drafts,null),b);assert.equal(b.text,'PRODUCT_B');assert.deepEqual(b.attachments,['source/b.pdf'])
  assert.deepEqual(drafts['project-a'].attachments,['source/a.pdf'])
  await createProjectForDraft(drafts,b,async()=>({id:'project-b'}))
  assert.equal(drafts['project-b'],b);assert.equal(draftFor(drafts,null).text,'')
})

test('failed project creation can retry the same draft without losing the request', async () => {
  const drafts=reactive({}),draft=draftFor(drafts,null);draft.text='keep request'
  await assert.rejects(createProjectForDraft(drafts,draft,async()=>{throw new Error('network failure')}))
  assert.equal(draftFor(drafts,null),draft)
  const p=await createProjectForDraft(drafts,draft,async()=>({id:'retry'}))
  assert.equal(p.id,'retry');assert.equal(drafts.retry.text,'keep request')
})
test('the first newly created draft stays reactive in the Vue composer', () => {
  const drafts = reactive({}); const current = computed(() => draftFor(drafts, 'first'))
  const canSend = computed(() => current.value.text.trim().length > 0 && !current.value.sending)
  assert.equal(canSend.value, false); current.value.text = 'design a box'; assert.equal(canSend.value, true)
  current.value.sending = true; assert.equal(canSend.value, false)
})

test('late poll and socket snapshots cannot undo a manual rename', () => {
  const manual={id:'a',title:'用户确认的名称',title_mode:'manual',title_revision:4}
  const late={id:'a',title:'旧的自动名称',title_mode:'auto',title_revision:3,active:'turn-running'}
  const value=mergeProjectName(manual,late)
  assert.equal(value.title,'用户确认的名称');assert.equal(value.title_revision,4)
  assert.equal(value.active,'turn-running')
  assert.equal(mergeProjectName(manual,{...late,title:'新的人工名称',title_revision:5}).title,'新的人工名称')
})
test('name updates stay scoped to their project across switches', () => {
  const a={id:'a',title:'A',title_revision:9},b={id:'b',title:'B',title_revision:1}
  assert.deepEqual(mergeProjectName(a,b),b)
  assert.equal(mergeProjectName(undefined,b).title,'B')
})

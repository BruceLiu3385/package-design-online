<script setup>
import {computed,nextTick,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {X,Download,ArrowUp,LoaderCircle,Pencil,MessageSquare,Scan, Eraser,RectangleHorizontal,Undo2,Redo2,Trash2,Minus,Plus,Maximize,MousePointer2} from 'lucide-vue-next'
import {imageRatios,normalizedPoint,regionForStroke,drawMarks} from './image-editor.js'
import './image-editor.css'
const props=defineProps({image:Object,url:String,downloadUrl:String,busy:Boolean,ready:Boolean,error:String})
const emit=defineEmits(['close','submit'])
const root=ref(null),frame=ref(null),canvas=ref(null),picture=ref(null),promptInput=ref(null)
const loaded=ref(false),loadError=ref(''),tool=ref('prompt'),size=ref(4),ratio=ref('auto'),prompt=ref(''),zoom=ref(1)
const strokes=ref([]),comments=ref([]),undoStack=ref([]),redoStack=ref([]),pending=ref(null),localError=ref(''),preparing=ref(false)
const bounds=ref({width:1000,height:650}),natural=ref({width:props.image.width,height:props.image.height})
let observer,drag=null,previousFocus,previousOverflow
const locked=computed(()=>props.busy||preparing.value)
const fit=computed(()=>Math.max(.01,Math.min((bounds.value.width-48)/natural.value.width,(bounds.value.height-48)/natural.value.height,1)))
const display=computed(()=>({width:Math.max(1,Math.round(natural.value.width*fit.value*zoom.value)),height:Math.max(1,Math.round(natural.value.height*fit.value*zoom.value))}))
const drawing=computed(()=>['annotate','erase'].includes(tool.value))
const eligible=computed(()=>loaded.value&&props.ready&&!locked.value&&(tool.value==='background'||tool.value==='resize'&&ratio.value!=='auto'||tool.value==='erase'&&strokes.value.length||prompt.value.trim()||comments.value.some(c=>c.text.trim()))&&(tool.value!=='erase'||strokes.value.length>0)&&!pending.value)
const hint=computed(()=>({annotate:'在图片上涂抹需要修改的位置，再描述修改要求。',comment:'点击图片放置评论，说明该位置要如何修改。',erase:'涂抹想移除的内容，AI 会补全选区背景。',background:'保留主体，移除背景并生成透明背景图片。',resize:'选择新的画面比例，AI 将重新构图或扩展背景。',prompt:'描述修改内容，或使用下方工具指定位置。'})[tool.value])
function copyState(){return JSON.parse(JSON.stringify({strokes:strokes.value,comments:comments.value}))}
function saveUndo(){undoStack.value.push(copyState());if(undoStack.value.length>40)undoStack.value.shift();redoStack.value=[]}
function restore(value){strokes.value=value.strokes;comments.value=value.comments;pending.value=null;paint()}
function undo(){if(locked.value||!undoStack.value.length)return;redoStack.value.push(copyState());restore(undoStack.value.pop())}
function redo(){if(locked.value||!redoStack.value.length)return;undoStack.value.push(copyState());restore(redoStack.value.pop())}
function clear(){if(locked.value)return;saveUndo();strokes.value=[];comments.value=[];pending.value=null;paint()}
function paint(){const c=canvas.value;if(!c)return;drawMarks(c.getContext('2d'),c.width,c.height,strokes.value,comments.value)}
function imageLoaded(){
 natural.value={width:picture.value.naturalWidth,height:picture.value.naturalHeight};loaded.value=true;loadError.value=''
 const scale=Math.min(1,2048/Math.max(natural.value.width,natural.value.height))
 canvas.value.width=Math.round(natural.value.width*scale);canvas.value.height=Math.round(natural.value.height*scale);paint()
}
function setTool(value){if(locked.value)return;tool.value=value;localError.value='';nextTick(()=>{if(value==='prompt')promptInput.value?.focus()})}
function start(event){
 if(!loaded.value||locked.value||event.button!==0)return
 const point=normalizedPoint(event,canvas.value.getBoundingClientRect())
 if(tool.value==='comment'){if(comments.value.length>=20){localError.value='每次最多添加 20 条评论';return}pending.value={...point,text:''};return}
 if(!drawing.value)return
 if(strokes.value.length>=100){localError.value='每次最多绘制 100 个选区，请清空部分选区';return}
 saveUndo();drag=event.pointerId;canvas.value.setPointerCapture(drag)
 strokes.value.push({kind:tool.value,points:[point],size:size.value/100});paint();event.preventDefault()
}
function move(event){
 if(drag!==event.pointerId)return
 const stroke=strokes.value.at(-1);if(stroke.points.length<1000)stroke.points.push(normalizedPoint(event,canvas.value.getBoundingClientRect()));paint()
}
function end(event){if(drag!==event.pointerId)return;drag=null;if(canvas.value.hasPointerCapture(event.pointerId))canvas.value.releasePointerCapture(event.pointerId)}
function addComment(){if(!pending.value?.text.trim())return;saveUndo();comments.value.push({...pending.value,text:pending.value.text.trim()});pending.value=null;paint()}
function removeComment(i){saveUndo();comments.value.splice(i,1);paint()}
async function submit(){
 if(!eligible.value)return
 preparing.value=true;localError.value=''
 try{
  let guide=null
  if(strokes.value.length||comments.value.length){
   const result=document.createElement('canvas');result.width=canvas.value.width;result.height=canvas.value.height
   const context=result.getContext('2d');context.drawImage(picture.value,0,0,result.width,result.height);context.drawImage(canvas.value,0,0)
   const blob=await new Promise(resolve=>result.toBlob(resolve,'image/png'));if(!blob)throw new Error('标注图生成失败，请重试')
   guide=new File([blob],'edit-guide.png',{type:'image/png'})
  }
  const edit={operation:tool.value,source:props.image.path,regions:strokes.value.map(stroke=>regionForStroke(stroke,natural.value.width,natural.value.height)),comments:comments.value.map(({x,y,text})=>({x,y,text}))}
  const text=prompt.value.trim()||({background:'移除这张图片的背景，保留主体和边缘细节。',resize:'按所选比例调整画面，保留主体，必要时扩展背景。',erase:'移除涂抹选区中的内容，自然补全背景。'})[tool.value]||'请按图片上的位置评论修改。'
  emit('submit',{edit,guide,text,ratio:ratio.value,background:tool.value==='background'?'transparent':'auto'})
 }catch(e){localError.value=e.message}finally{preparing.value=false}
}
function keydown(event){
 if(event.key==='Escape'){event.preventDefault();if(pending.value)pending.value=null;else if(!locked.value)emit('close')}
 if(event.key==='Tab'){const nodes=[...root.value.querySelectorAll('button,a[href],input,textarea,select')].filter(e=>!e.disabled&&e.getClientRects().length);if(!nodes.length)return;const first=nodes[0],last=nodes.at(-1);if(event.shiftKey&&(document.activeElement===first||document.activeElement===root.value)){event.preventDefault();last.focus()}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus()}}
 if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'&&!['INPUT','TEXTAREA'].includes(event.target.tagName)){event.preventDefault();event.shiftKey?redo():undo()}
}
onMounted(()=>{previousFocus=document.activeElement;previousOverflow=document.body.style.overflow;document.body.style.overflow='hidden';root.value.focus();observer=new ResizeObserver(entries=>{const rect=entries[0].contentRect;bounds.value={width:rect.width,height:rect.height}});observer.observe(frame.value)})
onBeforeUnmount(()=>{observer?.disconnect();document.body.style.overflow=previousOverflow;previousFocus?.focus()})
watch(()=>props.image.path,()=>{loaded.value=false;loadError.value='';strokes.value=[];comments.value=[];undoStack.value=[];redoStack.value=[];prompt.value='';zoom.value=1;ratio.value='auto';tool.value='prompt'})
</script>

<template>
 <section ref="root" class="image-editor" role="dialog" aria-modal="true" aria-label="图片编辑器" tabindex="-1" @keydown="keydown">
  <header class="editor-header"><div><b>图片编辑</b><span>{{natural.width}} × {{natural.height}} px</span></div><nav aria-label="图片查看工具"><button title="缩小" aria-label="缩小图片" @click="zoom=Math.max(.5,zoom-.25)"><Minus :size="16"/></button><span class="editor-zoom">{{Math.round(fit*zoom*100)}}%</span><button title="放大" aria-label="放大图片" @click="zoom=Math.min(3,zoom+.25)"><Plus :size="16"/></button><button title="适合窗口" aria-label="适合窗口" @click="zoom=1"><Maximize :size="16"/></button><a :href="downloadUrl" download><Download :size="16"/><span>下载原图</span></a><button aria-label="关闭图片编辑器" :disabled="locked" @click="emit('close')"><X :size="20"/></button></nav></header>
  <div class="editor-body">
   <div ref="frame" class="editor-viewport"><div class="editor-image-wrap"><div class="editor-stage" :style="{width:display.width+'px',height:display.height+'px'}"><img ref="picture" :src="url" :alt="image.prompt||'待编辑图片'" draggable="false" @load="imageLoaded" @error="loadError='图片加载失败，请关闭后重试'"><canvas ref="canvas" :class="{'is-drawing':drawing,'is-commenting':tool==='comment'}" aria-label="图片选区画布" @pointerdown="start" @pointermove="move" @pointerup="end" @pointercancel="end" @lostpointercapture="drag=null"></canvas></div></div><div v-if="!loaded" class="editor-loading"><LoaderCircle v-if="!loadError" class="spin"/><span>{{loadError||'正在载入原图…'}}</span></div></div>
   <aside v-if="comments.length||pending" class="editor-comments" aria-label="位置评论"><h2>位置评论 <span>{{comments.length}}</span></h2><form v-if="pending" @submit.prevent="addComment"><label>新评论 · {{Math.round(pending.x*100)}}%, {{Math.round(pending.y*100)}}%<textarea v-model="pending.text" aria-label="位置评论内容" maxlength="1000" placeholder="例如：把这里的叶子改成金色" autofocus></textarea></label><div><button type="button" @click="pending=null">取消</button><button :disabled="!pending.text.trim()">添加</button></div></form><article v-for="(comment,i) in comments" :key="i"><strong>{{i+1}}</strong><p>{{comment.text}}</p><button aria-label="删除位置评论" :disabled="locked" @click="removeComment(i)"><X :size="14"/></button></article></aside>
  </div>
  <footer class="editor-footer">
   <div class="editor-toolbar" role="toolbar" aria-label="图片编辑工具条"><button :class="{selected:tool==='prompt'}" :aria-pressed="tool==='prompt'" :disabled="locked" @click="setTool('prompt')"><MousePointer2 :size="16"/><span>查看</span></button><button :class="{selected:tool==='annotate'}" :aria-pressed="tool==='annotate'" :disabled="locked" @click="setTool('annotate')"><Pencil :size="16"/>标注</button><button :class="{selected:tool==='comment'}" :aria-pressed="tool==='comment'" :disabled="locked" @click="setTool('comment')"><MessageSquare :size="16"/>添加评论</button><button :class="{selected:tool==='background'}" :aria-pressed="tool==='background'" :disabled="locked" @click="setTool('background')"><Scan :size="16"/>移除背景</button><button :class="{selected:tool==='erase'}" :aria-pressed="tool==='erase'" :disabled="locked" @click="setTool('erase')"><Eraser :size="16"/>擦除</button><button :class="{selected:tool==='resize'}" :aria-pressed="tool==='resize'" :disabled="locked" @click="setTool('resize')"><RectangleHorizontal :size="16"/>调整大小</button><i></i><button aria-label="撤销标注" title="撤销" :disabled="locked||!undoStack.length" @click="undo"><Undo2 :size="16"/></button><button aria-label="重做标注" title="重做" :disabled="locked||!redoStack.length" @click="redo"><Redo2 :size="16"/></button><button aria-label="清空标注" title="清空标注和评论" :disabled="locked||!strokes.length&&!comments.length" @click="clear"><Trash2 :size="16"/></button></div>
   <div class="editor-options"><label v-if="drawing">画笔大小 <input v-model.number="size" aria-label="画笔大小" type="range" min="1" max="12" step=".5" :disabled="locked"><span>{{size}}%</span></label><label v-if="tool==='resize'">画面比例 <select v-model="ratio" aria-label="编辑图片比例" :disabled="locked"><option v-for="option in imageRatios" :key="option.value" :value="option.value">{{option.label}} {{option.short}}</option></select></label><p>{{hint}}</p></div>
   <p v-if="localError||error||!ready" class="editor-error" role="alert">{{localError||error||'请先检查生图服务连接和当前模型额度。'}}</p>
   <form class="editor-prompt" @submit.prevent="submit"><textarea ref="promptInput" v-model="prompt" aria-label="图片修改描述" maxlength="32000" placeholder="描述修改内容…" :disabled="locked" rows="1" @keydown.enter="e=>{if(!e.shiftKey&&!e.isComposing){e.preventDefault();submit()}}"></textarea><button aria-label="提交图片修改" :disabled="!eligible"><LoaderCircle v-if="locked" class="spin" :size="20"/><ArrowUp v-else :size="20"/></button></form><p class="editor-save-note">修改后生成新图片，原图保留 · 选区用于引导修改，结果以 AI 生成为准</p>
  </footer>
 </section>
</template>

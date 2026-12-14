export const imageRatios = [
 {value:'auto',label:'保持原比例',short:'原图'},
 {value:'square',label:'正方形',short:'1:1'},
 {value:'portrait34',label:'竖向',short:'3:4'},
 {value:'story',label:'故事版式',short:'9:16'},
 {value:'landscape43',label:'横向',short:'4:3'},
 {value:'wide',label:'宽屏',short:'16:9'},
]
export function normalizedPoint(event, rect) {
 return {x:Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),y:Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))}
}
export function regionForStroke(stroke,width=1,height=1) {
 const pad=stroke.size*Math.min(width,height)/2,points=stroke.points
 return {x:Math.max(0,Math.min(...points.map(p=>p.x))-pad/width),y:Math.max(0,Math.min(...points.map(p=>p.y))-pad/height),
  right:Math.min(1,Math.max(...points.map(p=>p.x))+pad/width),bottom:Math.min(1,Math.max(...points.map(p=>p.y))+pad/height)}
}
export function drawMarks(ctx,width,height,strokes,comments=[]) {
 ctx.clearRect(0,0,width,height)
 for(const stroke of strokes) {
  ctx.save();ctx.strokeStyle=stroke.kind==='erase'?'rgba(244,106,74,.48)':'rgba(114,155,255,.48)';ctx.fillStyle=ctx.strokeStyle
  ctx.lineWidth=stroke.size*Math.min(width,height);ctx.lineCap='round';ctx.lineJoin='round';ctx.beginPath()
  stroke.points.forEach((p,i)=>{if(i)ctx.lineTo(p.x*width,p.y*height);else ctx.moveTo(p.x*width,p.y*height)})
  if(stroke.points.length===1){const p=stroke.points[0];ctx.arc(p.x*width,p.y*height,ctx.lineWidth/2,0,2*Math.PI);ctx.fill()}else ctx.stroke()
  ctx.restore()
 }
 comments.forEach((c,i)=>{const radius=Math.max(14,Math.min(width,height)*.018);ctx.beginPath();ctx.arc(c.x*width,c.y*height,radius,0,Math.PI*2);ctx.fillStyle='#365f45';ctx.fill();ctx.fillStyle='#fff';ctx.font=`bold ${radius}px sans-serif`;ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(String(i+1),c.x*width,c.y*height)})
}

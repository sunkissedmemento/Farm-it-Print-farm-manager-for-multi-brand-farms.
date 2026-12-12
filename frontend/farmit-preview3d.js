/* Farm-it 0.2.11.3: offline orthographic 3D extrusion preview */
(()=>{
'use strict';
const c=document.getElementById('vcv'), slider=document.getElementById('vlayer'), info=document.getElementById('vinfo'), dlg=document.getElementById('vdlg');
if(!c||!slider||!info||!dlg||typeof drawV!=='function'||typeof openView!=='function')return;
let yaw=-Math.PI/4,pitch=Math.PI/5,zoom=1,px=0,py=0,drag=null,frame=0,last=null;
const g=c.getContext('2d'); if(!g)return;
const bar=document.createElement('div');bar.className='farmit-preview-tools';
function button(label,fn){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;bar.append(b);}
function preset(a,b){yaw=a;pitch=b;zoom=1;px=py=0;request();}
button('3D',()=>preset(-Math.PI/4,Math.PI/5));button('Top / 2D',()=>preset(0,Math.PI/2));button('Front',()=>preset(0,0));button('Side',()=>preset(Math.PI/2,0));button('Fit',()=>{zoom=1;px=py=0;request()});
button('Expand',()=>{dlg.classList.toggle('farmit-preview-expanded');request()});
const hint=document.createElement('span');hint.textContent='Drag to rotate · Right-drag to pan · Scroll to zoom';bar.append(hint);c.before(bar);dlg.classList.add('farmit-preview-dialog');
function request(){if(!frame)frame=requestAnimationFrame(()=>{frame=0;render()});}
function render(){
if(!V||!Array.isArray(V.layers)||!V.layers.length){g.clearRect(0,0,c.width,c.height);info.textContent='No extrusion moves found.';return;}
if(last!==V){last=V;yaw=-Math.PI/4;pitch=Math.PI/5;zoom=1;px=py=0;}
const bounds=V.bounds.map(Number);if(bounds.length!==4||!bounds.every(Number.isFinite))return;
const [x0,y0,x1,y1]=bounds,zs=V.layers.map(l=>Number(l.z)).filter(Number.isFinite),z0=Math.min(0,...zs),z1=Math.max(0,...zs),cx=(x0+x1)/2,cy=(y0+y1)/2,cz=(z0+z1)/2;
const W=Math.max(1,c.clientWidth),H=Math.max(1,c.clientHeight),dpr=Math.min(2,window.devicePixelRatio||1);if(c.width!==Math.round(W*dpr)||c.height!==Math.round(H*dpr)){c.width=Math.round(W*dpr);c.height=Math.round(H*dpr);}
g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,H);
const ca=Math.cos(yaw),sa=Math.sin(yaw),cb=Math.cos(pitch),sb=Math.sin(pitch);
function project(x,y,z){x-=cx;y-=cy;z-=cz;return [ca*x-sa*y,-(sa*x+ca*y)*sb-z*cb];}
const corners=[];for(const x of [x0,x1])for(const y of [y0,y1])for(const z of [z0,z1])corners.push(project(x,y,z));
const ex=corners.map(p=>p[0]),ey=corners.map(p=>p[1]),loX=Math.min(...ex),hiX=Math.max(...ex),loY=Math.min(...ey),hiY=Math.max(...ey),scale=Math.min(Math.max(1,W-48)/Math.max(1,hiX-loX),Math.max(1,H-48)/Math.max(1,hiY-loY))*zoom;
function point(x,y,z){const [u,v]=project(x,y,z);return [W/2+px+(u-(loX+hiX)/2)*scale,H/2+py+(v-(loY+hiY)/2)*scale];}
const n=Math.max(0,Math.min(V.layers.length-1,Number(slider.value)||0));
const style=getComputedStyle(document.documentElement),accent=style.getPropertyValue('--accent').trim()||'#42ba87';
function path(l){const s=l.s,z=Number(l.z);if(!Array.isArray(s)||!Number.isFinite(z))return;for(let j=0;j+3<s.length;j+=4){const a=point(s[j],s[j+1],z),b=point(s[j+2],s[j+3],z);g.moveTo(...a);g.lineTo(...b);}}
// Bounds outline represents extrusion footprint, not physical bed dimensions.
g.strokeStyle='#64748b';g.globalAlpha=.65;g.lineWidth=1;g.beginPath();[[x0,y0],[x1,y0],[x1,y1],[x0,y1]].forEach(([x,y],i)=>{const p=point(x,y,z0);i?g.lineTo(...p):g.moveTo(...p)});g.closePath();g.stroke();
g.strokeStyle='#a5b9cc';g.globalAlpha=.62;g.lineWidth=1;g.beginPath();for(let i=0;i<n;i++)path(V.layers[i]);g.stroke();g.strokeStyle=accent;g.globalAlpha=1;g.lineWidth=1.7;g.beginPath();path(V.layers[n]);g.stroke();
info.textContent=`Layer ${n+1} of ${V.layers.length} · Z ${V.layers[n].z} mm · ${pitch>1.56?'Top view':'3D toolpath'} · current layer highlighted`;
}
const original=openView;let ticket=0;
// Keep original file selection and endpoint, but clear stale canvas and report network errors.
openView=async function(fid){const t=++ticket;try{await original(fid);if(t===ticket)request();}catch(e){if(t===ticket)info.textContent='Could not read G-code preview.';}};
drawV=request;slider.oninput=request;
c.addEventListener('contextmenu',e=>e.preventDefault());c.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY,pan:e.button===2||e.shiftKey};c.setPointerCapture(e.pointerId);});c.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;if(drag.pan){px+=dx;py+=dy;}else{yaw+=dx*.008;pitch=Math.max(-1.5,Math.min(Math.PI/2,pitch+dy*.008));}request();});for(const e of ['pointerup','pointercancel','lostpointercapture'])c.addEventListener(e,()=>drag=null);
c.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.15,Math.min(15,zoom*Math.exp(-e.deltaY*.001)));request();},{passive:false});c.addEventListener('dblclick',()=>{zoom=1;px=py=0;request()});
if(typeof ResizeObserver!=='undefined')new ResizeObserver(()=>{if(dlg.open)request()}).observe(c);
})();

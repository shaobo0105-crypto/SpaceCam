import * as T from 'three';
import {reduced} from './brand.js';

export function flight(viewer,camera,controls,walk,renderer,invalidate){
 const canvas=renderer.domElement, host=viewer.querySelector('.viewport');
 const play=viewer.querySelector('#cinema'), save=viewer.querySelector('#save-film'), label=viewer.querySelector('#pose-label');
 const events=new AbortController(), direction=new T.Vector3();
 let idle;
 function wake(){
   clearTimeout(idle);viewer.classList.remove('quiet');
   idle=setTimeout(()=>{
     if(!recording&&!viewer.querySelector('.viewer-bar:hover,.tour:hover,.viewer-radius:hover,.performance:hover,.viewer-tools:hover')
       && !viewer.querySelector('#reset-view').disabled)viewer.classList.add('quiet');
   },3600);
 }
 for(const k of ['pointermove','pointerdown','wheel','keydown','focusin'])on(viewer,k,wake);
 const gate=document.createElement('div');
 gate.className='aperture';gate.innerHTML='<div></div><canvas></canvas>';
 const dust=gate.querySelector('canvas'), ink=dust.getContext('2d');
 const stars=Array.from({length:1450},()=>{
   const a=Math.random()*Math.PI*2, radius=.28+Math.random()**2*1.4;
   return [Math.cos(a)*radius,Math.sin(a)*radius,.35+Math.random()*3.1,Math.random()**3];
 });
 function traverse(u){
   const w=dust.width,h=dust.height,curve=u*u*(3-2*u),eye=curve*3.45;
   ink.clearRect(0,0,w,h);
   ink.globalAlpha=Math.min(1,u*8)*(1-u);
   ink.strokeStyle='white';
   const speed=.014+.13*Math.sin(Math.PI*u)**3;
   ink.save();ink.translate(w/2,h/2);ink.rotate(.11*curve);
   for(const [x,y,z,light] of stars){
     const depth=z-eye;
     if(depth<.09)continue;
     const front=h*.64/depth,tail=h*.64/(depth+speed);
     ink.globalAlpha=Math.min(1,u*8)*(1-u)*(.08+.76*light);
     ink.lineWidth=Math.min(4,(.55+light)/depth);
     ink.beginPath();ink.moveTo(x*front,y*front);ink.lineTo(x*tail,y*tail);ink.stroke();
   }
   ink.restore();
 }
 host.append(gate);
 let route=[],leg,auto=false,scale=1,recording,disposed=false;
 function stop(){
   if(leg?.portal){place(leg.to);walk.reset()}
   leg=null;auto=false;
   gate.classList.remove('cross');viewer.classList.remove('entering');
   play.textContent='自动漫游';play.ariaPressed='false';
 }
 function place(v){
   camera.position.copy(v.p);camera.fov=v.f;camera.updateProjectionMatrix();
   direction.set(0,0,-1).applyQuaternion(v.q);
   controls.target.copy(v.p).addScaledVector(direction,v.dist);
   controls.update();invalidate();
 }
 function current(){return {p:camera.position.clone(),q:camera.quaternion.clone(),f:camera.fov,dist:camera.position.distanceTo(controls.target)}}
 function start(index,now){
   walk.stop();
   const from=current(),to=route[index];
   const duration=T.MathUtils.clamp(2600+from.q.angleTo(to.q)*1000+from.p.distanceTo(to.p)/scale*1500,3000,6500);
   leg={from,to,index,now,duration};
   label.textContent='机位 '+(index+1)+' / '+route.length;
 }
 function toggle(){
   if(auto){stop();walk.reset();return}
   if(!route.length)return;
   stop();auto=true;play.ariaPressed='true';play.textContent='暂停漫游';
   const i=route.findIndex(v=>camera.position.distanceTo(v.p)<scale*.005 && camera.quaternion.angleTo(v.q)<.04);
   start((i+1)%route.length,performance.now());
 }
 play.onclick=toggle;
 function interrupt(){
   if(!leg)return;
   const touring=auto;
   stop();if(touring)walk.reset();
 }
 function on(target,k,fn){target.addEventListener(k,fn,{capture:true,signal:events.signal})}
 for(const type of ['pointerdown','wheel'])on(canvas,type,interrupt);
 on(window,'keydown',e=>{if(/^(Key[WASDQER]|Escape|ArrowLeft|ArrowRight)$/.test(e.code))interrupt()});
 for(const id of ['walk','reset-view','next-pose','prev-pose'])on(viewer.querySelector('#'+id),'click',interrupt);
 on(window,'keydown',e=>{
   if(e.target.matches?.('input,select,textarea')||document.querySelector('dialog[open]'))return;
   if(e.code==='ArrowLeft'||e.code==='ArrowRight')viewer.querySelector(e.code==='ArrowLeft'?'#prev-pose':'#next-pose').click();
 });
 function begin(mesh,views,radius,tour){
   stop();wake();scale=radius;
   route=views.map(v=>{
     const p=new T.Vector3(...v.position).applyMatrix4(mesh.matrixWorld);
     const dir=new T.Vector3(...v.forward).transformDirection(mesh.matrixWorld);
     const q=new T.Quaternion().setFromRotationMatrix(new T.Matrix4().lookAt(new T.Vector3(),dir,camera.up));
     return {p,q,f:T.MathUtils.clamp(v.fov||48,10,105),dist:scale*.32};
   });
   play.hidden=route.length<2;
   if(tour&&play.hidden)label.textContent='当前场景没有连续机位';
   save.hidden=!(window.MediaRecorder&&canvas.captureStream);
   if(reduced()||localStorage.warp==='off'){if(tour&&!play.hidden)toggle();return}
   const to=current(),from=current();
   from.f=Math.min(108,to.f+24);
   from.p.addScaledVector(camera.getWorldDirection(direction),-Math.min(to.dist*.18,scale*.055));
   leg={from,to,portal:true,now:performance.now(),duration:1430,tour};
   dust.width=Math.min(host.clientWidth,1600);dust.height=Math.round(dust.width/camera.aspect);
   gate.classList.add('cross');viewer.classList.add('entering');
   place(from);
 }
 function tick(time){
   if(!leg)return;
   const {from,to,index,now,duration,portal,tour}=leg;
   const u=T.MathUtils.clamp((time-now)/duration,0,1);
   if(portal)traverse(u);
   const t=portal?1-(1-u)**4:u*u*u*(u*(u*6-15)+10);
   place({p:from.p.clone().lerp(to.p,t),q:from.q.clone().slerp(to.q,t),dist:T.MathUtils.lerp(from.dist,to.dist,t),f:T.MathUtils.lerp(from.f,to.f,t)});
   if(u===1){
     if(portal){stop();if(tour&&!play.hidden)toggle()}
     else if(auto)start((index+1)%route.length,time);
   }
 }
 save.onclick=()=>{
   if(recording){if(recording.state==='recording')recording.stop();return}
   let stream;
   try{
     const mimeType=['video/webm;codecs=vp9','video/webm;codecs=vp8','video/webm'].find(m=>MediaRecorder.isTypeSupported(m));
     if(!mimeType)throw Error('当前环境不支持 WebM');
     stream=canvas.captureStream(30);
     const rec=new MediaRecorder(stream,{mimeType,videoBitsPerSecond:12000000}),parts=[];
     rec.ondataavailable=e=>{if(e.data.size)parts.push(e.data)};
     rec.onstop=()=>{
       stream.getTracks().forEach(t=>t.stop());recording=null;save.textContent='录制视频';
       if(!parts.length)return;
       const link=document.createElement('a');
       link.href=URL.createObjectURL(new Blob(parts,{type:mimeType}));link.download='SpaceCam-'+Date.now()+'.webm';
       link.click();setTimeout(()=>URL.revokeObjectURL(link.href),60000);
     };
     rec.onerror=()=>{save.textContent='录制中断'};
     rec.start(1000);recording=rec;save.textContent='停止并导出';invalidate();
   }catch(e){stream?.getTracks().forEach(t=>t.stop());save.textContent='录制失败';save.title=e.message}
 };
 return {begin,tick,stop,recording:()=>!!recording,
   dispose(){if(disposed)return;disposed=true;events.abort();clearTimeout(idle);stop();if(recording?.state==='recording')recording.stop()}};
}

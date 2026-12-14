// A projection of real COLMAP positions, available after pose estimation.
export function cloudPanel(host,url){
 const abort=new AbortController();
 let observer;
 fetch(url,{signal:abort.signal}).then(async res=>{
  if(!res.ok)return;
  const rows=await res.json();
  if(!rows.length||abort.signal.aborted)return;
  host.innerHTML='<section class="panel sparse"><div class="row"><h2>COLMAP 稀疏点云</h2><small>拖动旋转 · 滚轮缩放</small></div><canvas></canvas></section>';
  const canvas=host.querySelector('canvas'),c=canvas.getContext('2d');
  const axes=[0,1,2].map(i=>rows.map(p=>p[i]).sort((a,b)=>a-b));
  const n=rows.length,mid=axes.map(a=>a[n>>1]);
  const scale=Math.max(.00001,...axes.map(a=>a[Math.floor(n*.96)]-a[Math.floor(n*.04)]));
  const pts=rows.map(([x,y,z,r,g,b])=>[(x-mid[0])/scale,(y-mid[1])/scale,(z-mid[2])/scale,'rgb('+r+','+g+','+b+')']);
  let yaw=0,pitch=.2,zoom=1;
  function draw(){
   const w=canvas.width,h=canvas.height,cy=Math.cos(yaw),sy=Math.sin(yaw),cx=Math.cos(pitch),sx=Math.sin(pitch);
   c.clearRect(0,0,w,h);
   for(const [x,y,z,color] of pts){
    const depth=z*cy-x*sy, k=zoom*h*.76/(1+Math.max(-.7,(depth*cx+y*sx)*.35));
    c.fillStyle=color;c.fillRect(w/2+(x*cy+z*sy)*k,h/2+(y*cx-depth*sx)*k,2.6,2.6);
   }
  }
  canvas.onpointerdown=e=>canvas.setPointerCapture(e.pointerId);
  canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId)){yaw+=e.movementX*.01;pitch+=e.movementY*.01;draw()}};
  canvas.onwheel=e=>{e.preventDefault();zoom=Math.min(10,Math.max(.1,zoom*Math.exp(-e.deltaY*.001)));draw()};
  observer=new ResizeObserver(()=>{canvas.width=canvas.clientWidth*1.5;canvas.height=canvas.clientHeight*1.5;draw()});
  observer.observe(canvas);
 }).catch(e=>{if(!abort.signal.aborted)console.warn(e)});
 return ()=>{abort.abort();observer?.disconnect()};
}

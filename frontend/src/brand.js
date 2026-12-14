export const reduced=()=>localStorage.motion==='reduced'||(!localStorage.motion&&matchMedia('(prefers-reduced-motion: reduce)').matches);
export async function launch() {
  const intro=document.querySelector('#intro'), logo=document.querySelector('#mark');
  if(reduced()){intro.remove();return}
  let done=false,frame;
  function skip(){done=true;cancelAnimationFrame(frame);intro.remove();window.removeEventListener('keydown',skip)}
  intro.onclick=skip;window.addEventListener('keydown',skip);
  setTimeout(skip,2700);
  try{await logo.decode()}catch{skip();return}
  const c=intro.querySelector('canvas').getContext('2d');
  c.drawImage(logo,0,0,224,224);
  const px=c.getImageData(0,0,224,224).data, dots=[];
  for(let i=0;i<224*224;i+=3){
    const j=i*4;
    if(px[j+1]<80)continue;
    const a=Math.random()*6.283,r=70+Math.random()*345;
    dots.push([i%224-112,Math.floor(i/224)-112,a,r,Math.random()*.31,
      'rgb('+px[j]+','+px[j+1]+','+px[j+2]+')']);
  }
  const start=performance.now();
  function tick(now){
    if(done)return;
    c.clearRect(0,0,850,460);
    const t=(now-start)/1340;
    c.globalAlpha=Math.min(1,Math.max(0,(t-.74)/.26));
    c.drawImage(logo,313,118,224,224);
    c.globalAlpha=(1-c.globalAlpha)*Math.min(1,t*3);
    for(const [x,y,a,r,lag,color] of dots){
      const u=Math.min(1,Math.max(0,(t-lag)/.69)), k=1-u*u*(3-2*u);
      const b=a+k*1.8;
      c.fillStyle=color;c.fillRect(x+425+r*k*Math.cos(b),y+230+r*k*Math.sin(b)*.62,2,2);
    }
    if(t<1)frame=requestAnimationFrame(tick);
  }
  frame=requestAnimationFrame(tick);
}

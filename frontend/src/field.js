import {reduced} from './brand.js';
// Project a field of layered ripples in depth. No textures or remote assets.
export function field(canvas){
 const gl=canvas.getContext('webgl',{alpha:true,antialias:false,powerPreference:'low-power'});
 if(!gl)return ()=>{};
 const program=gl.createProgram();
 function shader(kind,source){
   const sh=gl.createShader(kind);gl.shaderSource(sh,source);gl.compileShader(sh);
   if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));
   gl.attachShader(program,sh);
 }
 shader(gl.VERTEX_SHADER,`
 precision highp float;
 attribute vec3 seed;
 uniform vec4 motion;
 uniform vec4 pointer;
 uniform vec4 wake;
 uniform vec4 waves[3];
 varying vec4 tint;
 void main(){
   float t=motion.x, z=seed.y, noise=seed.z;
   float x=seed.x;
   float y=.07+(.48+.14*cos(t*.31))*sin(3.9*x-.25+z*2.5+sin(t*.22)*.68)
         +.13*cos(7.3*x+z*4.+sin(t*.25)*.46)+.06*sin(10.*x+z*7.-t*.58);
   y+=z*.43-.3;
   float depth=1.+.38*z;
   vec2 p=vec2(x,y)/depth;
   p+=motion.yz*(.02+z*.06);
   float luminous=pow(.5+.5*cos(z*17.+x*2.+t*.42),5.);
   float a=(.16+luminous*.49+.4*pow(max(noise,0.),5.))*(1.-smoothstep(.55,1.,abs(z)));
   vec3 color=vec3(.78+.19*cos(z*5.2+x*2.6+t*.23));
   if(noise>.966){
     p.y+=(noise-.982)*33.*(.5+.5*sin(x*153.+z*70.));
     a*=.75;
   }
   if(noise<0.){
     p=vec2(x,z)+vec2(.025*cos(t*.4+x*12.),t*.014);
     p.y=mod(p.y+1.,2.)-1.;
     a=-noise*.52;color=vec3(.93);
   }
   a*=smoothstep(-.95,.42,p.x)*smoothstep(-.94,-.31,p.y);
   // Work in units of screen height so a wave stays circular after resize.
   vec2 aspect=vec2(pointer.w,1.);
   vec2 delta=(p-pointer.xy)*aspect;
   float d=length(delta);
   float halo=pointer.z*exp(-d*d*14.);
   vec2 radial=delta/max(.001,d);
   float lift=halo*(1.-.26*z);
   vec2 shift=radial*min(d,.095)*lift + vec2(-delta.y,delta.x)*lift*.38;
   vec2 trail=(p-wake.xy)*aspect;
   float tail=exp(-dot(trail,trail)*23.)*pointer.z;
   shift+=wake.zw*tail*(.14+.06*z);
   float gleam=halo*.54+tail*.26;
   for(int i=0;i<3;i++){
     vec2 ray=(p-waves[i].xy)*aspect;
     float dist=length(ray);
     float age=waves[i].z;
     float offset=dist-(1.-pow(1.-age,3.))*1.22;
     float pulse=exp(-offset*offset*165.)*(1.-age)*waves[i].w;
     shift+=ray/max(.001,dist)*pulse*.087*cos(offset*21.);
     gleam+=pulse;
   }
   p+=shift/aspect;
   a=a*(1.+gleam*1.45)+gleam*(noise<0.?.32:.038);
   tint=vec4(color,min(1.,a*.86));
   gl_Position=vec4(p,0.,1.);
   gl_PointSize=motion.w*(1.+min(.65,gleam*.32))*(noise<0.?2.-noise*4.:(1.8+1.55*noise+1.1*luminous)/depth);
 }`);
 shader(gl.FRAGMENT_SHADER,`
 precision mediump float;
 varying vec4 tint;
 void main(){
   vec2 d=gl_PointCoord-.5;
   gl_FragColor=vec4(tint.rgb,tint.a*exp(-16.*dot(d,d)));
 }`);
 gl.linkProgram(program);
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 gl.useProgram(program);
 const points=[];
 for(let i=0;i<164;i++)for(let j=0;j<520;j++)
   points.push((j+Math.random()*.14)/177-1.47,(i+Math.random()*.17)/82-1,Math.random());
 for(let i=0;i<1050;i++)points.push(Math.random()*2-1,Math.random()*2-1,-Math.random());
 gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(points),gl.STATIC_DRAW);
 const attr=gl.getAttribLocation(program,'seed'),uniform=gl.getUniformLocation(program,'motion');
 gl.enableVertexAttribArray(attr);gl.vertexAttribPointer(attr,3,gl.FLOAT,false,0,0);
 gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE);
 const cursor=gl.getUniformLocation(program,'pointer'), trail=gl.getUniformLocation(program,'wake');
 const rings=gl.getUniformLocation(program,'waves[0]');
 const waves=new Float32Array(12), times=[-1e5,-1e5,-1e5];
 let x=0,y=0,dx=0,dy=0,tx=0,ty=0,power=0,inside=false,ring=0;
 let last=-100,raf,scale,phase=0,freeze=false,previousPage;
 function track(e){
   if(freeze||document.body.dataset.page!=='home')return;
   dx=e.clientX/innerWidth*2-1;dy=1-e.clientY/innerHeight*2;
   if(!inside&&power<.05){x=tx=dx;y=ty=dy}
   inside=true;
 }
 addEventListener('pointermove',track,{passive:true});
 addEventListener('pointerdown',e=>{
   if(e.button!==0||e.target.closest('dialog, input, select, textarea, .viewer')||freeze||document.body.dataset.page!=='home')return;
   track(e);
   times[ring]=performance.now();waves[ring*4]=dx;waves[ring*4+1]=dy;
   ring=(ring+1)%3;
 },{passive:true});
 const leave=()=>{inside=false};
 document.documentElement.addEventListener('pointerleave',leave);
 addEventListener('blur',leave);
 addEventListener('pointerup',e=>{if(e.pointerType!=='mouse')leave()});
 function paint(now){
   const idle=freeze||document.body.dataset.page!=='home';
   if(!idle&&!document.hidden)raf=requestAnimationFrame(paint);
   const dt=Math.min(.065,Math.max(0,(now-last)*.001));
   const responsive=inside||now-Math.max(...times)<1450;
   if(!idle&&dt<(responsive ? .014 : .031))return;
   last=now;
   if(!idle)phase+=dt;
   const follow=1-Math.exp(-dt*21),lag=1-Math.exp(-dt*7);
   x+=(dx-x)*follow;y+=(dy-y)*follow;
   tx+=(x-tx)*lag;ty+=(y-ty)*lag;
   power+=((inside?1:0)-power)*lag;
   const aspect=canvas.width/canvas.height;
   for(let i=0;i<3;i++){
     waves[4*i+2]=Math.max(0,Math.min(1,(now-times[i])/1450));
     waves[4*i+3]=idle?0:1;
   }
   gl.clear(gl.COLOR_BUFFER_BIT);
   gl.uniform4f(uniform,phase,idle?0:x*.48,idle?0:y*.48,scale);
   gl.uniform4f(cursor,x,y,idle?0:power,aspect);
   gl.uniform4f(trail,tx,ty,(x-tx)*aspect,y-ty);
   gl.uniform4fv(rings,waves);
   gl.drawArrays(gl.POINTS,0,points.length/3);
 }
 function refresh(){
   cancelAnimationFrame(raf);
   const page=document.body.dataset.page;
   freeze=reduced();
   if(page!==previousPage||freeze||document.hidden){
     previousPage=page;inside=false;power=0;times.fill(-1e5);
   }
   if(page==='view'||document.hidden||gl.isContextLost())return;
   const ratio=Math.min(devicePixelRatio,Math.sqrt(2100000/(innerWidth*innerHeight)));
   canvas.width=Math.max(1,Math.floor(innerWidth*ratio));canvas.height=Math.max(1,Math.floor(innerHeight*ratio));
   scale=Math.max(.86,canvas.width/1250);
   gl.viewport(0,0,canvas.width,canvas.height);last=-100;paint(performance.now());
 }
 matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change',refresh);
 addEventListener('resize',refresh);document.addEventListener('visibilitychange',refresh);
 return refresh;
}

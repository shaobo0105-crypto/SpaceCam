import {icon} from './icons.js';
import {launch,reduced} from './brand.js';
import {field} from './field.js';

const $=id=>document.getElementById(id);
let refresh=()=>{};
export function shell(){
  document.querySelectorAll('[data-icon]').forEach(a=>a.insertAdjacentHTML('afterbegin',icon(a.dataset.icon,18)));
  launch();
  try{refresh=field($('tide'))}catch(e){console.warn('粒子背景',e)}
  const dialog=$('commands'), input=dialog.querySelector('input');
  function open(){dialog.showModal();input.value='';input.focus();dialog.querySelector('p').textContent='按 Esc 关闭'}
  $('shortcut').onclick=open;
  addEventListener('keydown',e=>{
    if(e.ctrlKey&&e.code==='KeyK'){e.preventDefault();open()}
  });
  dialog.onclick=e=>{if(e.target===dialog)dialog.close()};
  const rules=[
    ['导入素材',/导入|新建|上传/,'scan'],['构建任务',/任务|构建|重建|进度/,'tasks'],
    ['作品库',/作品|我的空间|列表/,'spaces'],['打开模型',/打开模型|本机模型/,'view'],
    ['设置',/设置|作者|版本/,'settings'],['首页',/首页|主页/,'home'],
    ['自动漫游',/漫游|参观|暂停|停止/,'#cinema'],['上一机位',/上一/,'#prev-pose'],['下一机位',/下一/,'#next-pose'],
    ['重置视角',/重置|复位/,'#reset-view'],['全屏',/全屏/,'#fullscreen']
  ];
  function run(s){
    const rule=rules.find(r=>r[1].test(s));
    if(!rule){dialog.querySelector('p').textContent='请从上方选择一条快捷指令。';return}
    const key=rule[2];
    if(key.startsWith('#')){
      const b=document.querySelector(key);
      if(!b||b.hidden||b.disabled){dialog.querySelector('p').textContent='请先打开支持此操作的三维场景。';return}
      dialog.close();
      if(key==='#cinema'&&/暂停|停止/.test(s)&&b.ariaPressed!=='true')return;
      b.click();
    }else {dialog.close();location.hash=key}
  }
  for(const [name] of rules){
    const btn=document.createElement('button');btn.textContent=name;btn.onclick=()=>run(name);
    dialog.querySelector('.actions').append(btn);
  }
  dialog.querySelector('form').onsubmit=e=>{e.preventDefault();run(input.value)};
  window.chrome?.webview?.addEventListener('message',e=>{
    const select=$('addresses');
    if(!select||typeof e.data!=='string')return;
    const list=e.data.split('|').filter(a=>/^http:\/\/[\d.]+:8765$/.test(a));
    select.replaceChildren(...list.map(a=>new Option(a,a)));
    if(!list.length)select.add(new Option('未发现局域网地址',''));
    $('copy').disabled=!list.length;
  });
}
export function pageStyle(page){
  document.body.dataset.page=page;
  const key=page==='task'?'tasks':page;
  document.querySelectorAll('header a').forEach(a=>a.classList.toggle('active',a.hash==='#'+key));
  refresh();
}
export function systemPanel(){
  return '<div class="monitor"><div><span class="eyebrow">SYSTEM</span><h2>设备状态</h2><p id="device"></p></div>'+
    ['gpu','ram'].map((k,i)=>'<div><p>'+(i?'系统内存':'GPU 显存')+'<b id="'+k+'-usage"></b></p><progress id="'+k+'-meter"></progress><small id="'+k+'-free"></small></div>').join('')+
    '<p class="subtle" id="system-detail"></p></div>';
}
export function monitor(system,connection){
  let timer,disposed=false;
  function render(s){
    if(disposed||!$('device'))return;
    $('device').textContent=s.gpu?.name||'未检测到可用显卡';
    $('system-detail').textContent=s.message||'本地服务连接中断';
    for(const k of ['gpu','ram']){
      const d=s[k],meter=$(k+'-meter'),known=d?.free!=null&&d.total>0;
      meter.hidden=!known;
      $(k+'-usage').textContent=known?Math.round(100*(1-d.free/d.total))+'%':'';
      $(k+'-free').textContent=known?'可用 '+(d.free/1024).toFixed(1)+' / '+(d.total/1024).toFixed(1)+' GB':d?.total?'总计 '+(d.total/1024).toFixed(1)+' GB · 暂无用量':'暂无数据';
      if(known){meter.max=d.total;meter.value=d.total-d.free}
    }
  }
  render(system);
  async function tick(){
    if(!document.hidden)render(await connection());
    if(!disposed)timer=setTimeout(tick,5000);
  }
  timer=setTimeout(tick,5000);
  return ()=>{disposed=true;clearTimeout(timer)};
}
export function settings(root,toast){
  root.innerHTML='<h1>设置</h1><div class="prefs"><section class="panel about"><img alt="" src="'+$('mark').src+'"><h2>SpaceCam</h2><p>Capture Reality. Relive Space.</p><p>捕捉现实，重现空间。</p><dl><dt>桌面版本</dt><dd>7.0</dd><dt>创作者</dt><dd>wanci</dd></dl></section>'+
  '<div><section class="panel"><h2>空间体验</h2>'+
  '<label class="setting">进入空间时播放穿越动效<input type="checkbox" id="warp"></label>'+
  '<label class="setting">减少动态效果<input type="checkbox" id="reduce"></label>'+
  '<p class="subtle">减少动态效果会关闭启动动画、背景流动和穿越动效。</p></section>'+
  '<section class="panel"><h2>手机 3D 相册</h2><p class="subtle">在同一局域网的手机相册中填写电脑地址，即可浏览已完成的作品。</p>'+
  '<div class="actions"><select id="addresses" aria-label="相册地址"><option>请从桌面应用获取地址</option></select><button id="copy" disabled>复制地址</button></div></section></div></div>'+
  '<section class="panel section">'+systemPanel()+'</section>';
  $('warp').checked=localStorage.warp!=='off';$('reduce').checked=reduced();$('warp').disabled=reduced();
  $('warp').onchange=e=>{localStorage.warp=e.target.checked?'on':'off'};
  $('reduce').onchange=e=>{localStorage.motion=e.target.checked?'reduced':'full';$('warp').disabled=reduced();refresh()};
  $('copy').onclick=async()=>{try{await navigator.clipboard.writeText($('addresses').value);toast('地址已复制')}catch{toast('请手动复制上方地址')}};
  window.chrome?.webview?.postMessage('addresses');
}
export function qualityPicker(system,escapeHTML){
 const rec=system.recommended;
 const options=Object.entries(system.qualities||{});
 return '<form><fieldset class="quality"><legend>构建精度</legend><label class="automatic"><input type="radio" name="quality" value="auto" checked>自动推荐'+(rec?' · '+escapeHTML(rec):'')+'</label><div class="levels">'+
 options.map(([value,label])=>{
   const [title,gpu,...memory]=label.split(' · ').map(escapeHTML);
   return '<label><input type="radio" name="quality" value="'+escapeHTML(value)+'"><b>'+title+'</b><span>'+gpu+'</span><small>'+memory.join(' · ')+'</small></label>'
 }).join('')+'</div>'+
 (system.supports_priority?'<label class="priority-option"><input type="checkbox" name="priority">'+
 '<span><b>画质优先</b><small>单视频尝试跨视角校准与高清细化。环绕拍摄可自动提取主体，保留完整场景。最高 1080p · 24,000 步，资源不足时会降档。</small></span></label>':'')+
 '<small>以上为参考配置，资源不足时会自动降档。</small></fieldset></form>';
}

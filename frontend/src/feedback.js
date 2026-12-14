import {reduced} from './brand.js';
import './feedback.css';

export function fileDrops(toast) {
  let receive, timeout;
  const veil = document.createElement('div');
  veil.id = 'file-drop';
  veil.hidden = true;
  veil.innerHTML = '<strong>松开以导入素材</strong><span>一段视频或一组照片</span>';
  document.body.append(veil);
  function clear() {
    clearTimeout(timeout);
    veil.hidden = true;
  }
  function over(event) {
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'copy';
    veil.hidden = false;
    clearTimeout(timeout);
    timeout = setTimeout(clear, 900);
  }
  window.addEventListener('dragenter', over);
  window.addEventListener('dragover', over);
  window.addEventListener('dragleave', event => {
    if (!event.relatedTarget) clear();
  });
  window.addEventListener('drop', event => {
    clear();
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault();
    const files = [...event.dataTransfer.files];
    if (!files.length || files.some(file => !/\.(mp4|mov|webm|mkv|3gp|m4v|jpg|jpeg|png|webp|heic|heif|avif)$/i.test(file.name))) {
      return toast('请拖入支持的视频或照片文件');
    }
    if (files.length > 180 || files.some(file => file.size > 1073741824 || !file.size)) {
      return toast('请检查文件大小，单个文件最多 1 GiB，一次最多 180 份');
    }
    if (files.filter(file => /\.(mp4|mov|webm|mkv|3gp|m4v)$/i.test(file.name)).length > 1) {
      return toast('每个项目只支持一段视频');
    }
    if (receive) receive(files);
    else {
      queued = files;
      location.hash = '#scan';
    }
  });
  let queued;
  return handler => {
    receive = handler;
    if (handler && queued) {
      const items = queued;
      queued = null;
      handler(items);
    }
  };
}

export function pulse(node) {
  if (!node || reduced()) return;
  node.animate([
    {boxShadow:'0 0 0 0 #53ffbf99', transform:'scale(.98)'},
    {boxShadow:'0 0 0 14px #53ffbf00', transform:'scale(1)'}
  ], {duration:540,easing:'cubic-bezier(.16,.8,.26,1)'});
}

export function meter(project, previous) {
  const node = document.querySelector('.build-meter');
  if (!node) return;
  const value = Number(project.progress);
  const output = node.querySelector('output');
  const bar = node.querySelector('progress');
  function paint(n) {
    bar.value = n;
    output.textContent = String(Math.floor(n)).padStart(2,'0') + '%';
  }
  if (reduced() || previous == null || value <= previous) return paint(value);
  const start = performance.now();
  function frame(now) {
    if (!node.isConnected) return;
    const t = Math.min(1,Math.max(0,(now-start)/670));
    paint(previous+(value-previous)*(1-(1-t)**3));
    if (t < 1) requestAnimationFrame(frame);
    else if (project.status === 'complete') pulse(node);
  }
  requestAnimationFrame(frame);
}

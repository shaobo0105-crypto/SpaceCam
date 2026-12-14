import './style.css';
import {taskMetrics} from './live.js';
import './studio.css';
import {icon} from './icons.js';
import {shell,pageStyle,settings,monitor,systemPanel,qualityPicker} from './studio.js';
import {cloudPanel} from './sparse.js';
import {interactions,showcase,changePage,tagCover} from './motion.js';
import {fileDrops, pulse, meter} from './feedback.js';
const acceptDrop = fileDrops(toast);
document.addEventListener('click', event => {
  pulse(event.target.closest('button.primary:not(:disabled), a.primary, .levels label'));
}, true);
shell();
interactions();

const app = document.querySelector('#app');
const statusLabels = {
  draft: '未提交', ready: '待确认构建', queued: '重建排队中', preparing: '素材处理', colmap: '相机位姿',
  training: '高斯训练', exporting: '导出模型', complete: '重建完成', failed: '需要处理',
};
const projectStatus = project => project.status === 'complete' && project.coverage_partial
  ? '局部重建完成' : statusLabels[project.status];
let cleanup = () => {};
let viewSequence = 0;
let toastTimer;

const escapeHTML = (v) => String(v ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const projectPath = id => '/api/projects/' + id;
const modelPath = id => projectPath(id) + '/model.ply';
const dateLabel = value => new Date(value).toLocaleString('zh-CN');
const scanLink = '<a class="button primary" href="#scan">' + icon('upload') + '导入素材</a>';

async function api(path, method = 'GET', data) {
  const response = await fetch(path, {
    method, cache: 'no-store',
    ...(data === undefined ? {} : {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)}),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === 'string' ? error.detail : '请求失败（' + response.status + '）');
  }
  return response.status === 204 ? null : response.json();
}

function toast(message) {
  const el = document.querySelector('#toast');
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4500);
}

// Navigation and status panels can ask for the same hardware sample together.
let statusRequest, latestSample, sampleTime=-Infinity;
function connection(){
  if(statusRequest)return statusRequest;
  if(latestSample&&performance.now()-sampleTime<2200)return Promise.resolve(latestSample);
  statusRequest=probe().finally(()=>{statusRequest=null});
  return statusRequest;
}

async function probe() {
  const el = document.querySelector('#connection');
  try {
    const system = await api('/api/system');
    latestSample=system;
    sampleTime=performance.now();
    el.textContent = '本地在线';
    el.dataset.online = 'true';
    el.title = system.message;
    return system;
  } catch {
    el.textContent = '连接中断';
    el.dataset.online = 'false';
    return {};
  }
}

const qualityInput = system => qualityPicker(system,escapeHTML);

async function startReconstruction(id, button, onSuccess) {
  button.disabled = true;
  try {
    const picker = button.closest('.panel').querySelector('.quality');
    if (picker) picker.disabled = true;
    const query = new URLSearchParams();
    if (picker) {
      const quality = picker.querySelector('input[name="quality"]:checked').value;
      query.set('quality', quality);
      if (quality === 'high' && picker.querySelector('input[name="priority"]')?.checked)
        query.set('priority', 'true');
    }
    await api(projectPath(id) + '/reconstruct' + (picker ? '?' + query : ''), 'POST');
    onSuccess();
  } catch (error) {
    toast(error.message);
    button.disabled = false;
    const picker = button.closest('.panel')?.querySelector('.quality');
    if (picker) picker.disabled = false;
  }
}

function buildCard(project, manage, canStart, system) {
  const card = document.createElement('article');
  card.className = 'panel card '+project.status;
  if(manage===false && document.body.dataset.page==='home' && project.status!=='ready'){
    const target=project.status==='draft'?'scan':project.status==='complete'?'view':'task';
    card.innerHTML='<a href="#'+target+'/'+project.id+'"><div class="thumb">'+icon(target==='view'?'cube':'pulse',26)+
      (target==='view'?'<img alt="" loading="lazy" src="'+projectPath(project.id)+'/thumbnail.jpg">':'')+'</div>'+
      '<div><h2>'+escapeHTML(project.name)+'</h2><small>'+projectStatus(project)+' · '+escapeHTML(new Date(project.created_at).toLocaleDateString())+'</small></div>'+icon('next',16)+'</a>';
    tagCover(card.querySelector('img'),project.id);
    card.querySelector('img')?.addEventListener('error',e=>e.target.remove());
    return card;
  }
  const id = project.id;
  const done = project.status === 'complete';
  const ready = project.status === 'ready';
  const draft = project.status === 'draft';
  card.innerHTML = (done ? '<a href="#view/'+id+'"><img alt="" loading="lazy" src="' + projectPath(id) + '/thumbnail.jpg"></a>' : '') +
    '<h2>' + escapeHTML(project.name) + '</h2><p class="subtle">' +
    escapeHTML(dateLabel(project.created_at)) + ' · ' + projectStatus(project) +
    (ready ? ' · ' + project.media.length + ' 份素材' : '') + '</p><div class="actions">' +
    (ready && canStart ? qualityInput(system) + '<button class="primary" data-action="start">开始构建</button>' : '') +
    (done ? '<a class="button" href="#view/'+id+'/tour">自动漫游</a>':'') +
    '<a class="button" href="#' + (done ? 'view' : draft ? 'scan' : 'task') + '/' + id + '">' +
    (done ? '浏览场景' : draft ? '继续扫描' : '任务进度') + '</a>' +
    (done && project.registered_frames ? '<a class="button" href="#task/' + id + '">扫描报告</a>' : '') +
    (done && manage ? '<a class="button" href="' + modelPath(id) + '?download=true">下载 PLY</a>' : '') +
    (manage ? '<button data-action="rename">重命名</button><button data-action="delete">删除</button>' : '') +
    '</div>';
  tagCover(card.querySelector('img'),id);
  card.querySelector('img')?.addEventListener('error', event => event.target.remove());
  card.addEventListener('click', async event => {
    const action = event.target.dataset.action;
    if (action === 'start') {
      await startReconstruction(id, event.target, () => { location.hash = '#task/' + id; });
      return;
    }
    try {
      if (action === 'rename') {
        const name = prompt('修改扫描名称', project.name)?.trim();
        if (!name) return;
        await api(projectPath(id), 'PATCH', {name});
      }
      if (action === 'delete' && confirm('删除「' + project.name + '」以及本地素材和模型？')) {
        await api(projectPath(id), 'DELETE');
        if (card.isConnected) route();
      }
    } catch (error) { toast(error.message); }
  });
  return card;
}

async function library(sequence, page) {
  const system = await connection();
  if (sequence !== viewSequence) return;
  const home = page === 'home';
  const tasks = page === 'tasks';
  const pending = '<section class="section" id="pending" hidden><h2>待确认构建</h2><div class="grid" id="pending-cards"></div></section>';
  app.innerHTML = home ?
    '<section class="intro-copy"><div><span class="eyebrow">SPACECAM　 /　 07</span>'+
    '<h1>捕捉现实，<br><em>重现空间。</em></h1><p>Capture Reality. Relive Space.</p>'+
    '<div class="actions">'+scanLink+'<a class="button" href="#tasks" id="build-link">'+icon('cube')+'开始构建</a></div>'+
    '<a class="open-local" href="#view">'+icon('eye',17)+'打开本机模型</a></div></section>'+
    '<section class="recent"><div class="row"><h2>最近扫描</h2><a href="#spaces">全部作品 '+icon('next',15)+'</a></div><div id="cards" class="grid"></div></section>'+
    pending+'<section class="section panel">'+systemPanel()+'</section>' :
    '<div class="row"><h1>'+(tasks?'构建任务':'作品库')+'</h1><div class="actions">'+scanLink+
    (tasks?'':'<a class="button" href="#view">打开本机模型</a>')+'</div></div>'+
    pending+'<section class="section grid" id="cards"></section>';
  const stopShowcase=home?showcase(app):()=>{};
  const stopMonitor = home ? monitor(system,connection) : ()=>{};
  const syncStatus = document.createElement('p');
  syncStatus.className = 'error section';
  syncStatus.setAttribute('role', 'status');
  syncStatus.hidden = true;
  app.append(syncStatus);
  let canStart = system.can_start_reconstruction;
  const systemDetail = document.querySelector('#system-detail');

  const cards = document.querySelector('#cards');
  const pendingSection = document.querySelector('#pending');
  const pendingCards = document.querySelector('#pending-cards');
  let lastSnapshot, timer;
  async function refresh() {
    try {
      const projects = await api('/api/projects');
      if (canStart === undefined) {
        const online = await connection();
        canStart = online.can_start_reconstruction;
        if (systemDetail && online.message) systemDetail.textContent = online.message;
      }
      if (sequence !== viewSequence) return;
      syncStatus.hidden = true;
      const snapshot = JSON.stringify([canStart, ...projects.map(p => [p.id, p.name, p.status, p.media.length])]);
      if (snapshot !== lastSnapshot) {
        lastSnapshot = snapshot;
        const waiting = projects.filter(project => project.status === 'ready');
        const recent = projects.filter(project => project.status !== 'ready' && (!tasks || project.status !== 'draft'));
        const shown = home ? recent.slice(0, 3) : recent;
        if(home) {
          const link=document.querySelector('#build-link');
          link.href=waiting.length===1?'#task/'+waiting[0].id:waiting.length?'#tasks':'#scan';
          link.title=waiting.length?'选择精度，确认构建':'先导入素材，再确认构建';
          link.innerHTML=icon('cube')+'开始构建'+(waiting.length?' · '+waiting.length:'');
        }
        pendingSection.hidden = !waiting.length;
        pendingCards.replaceChildren(...waiting.map(project => buildCard(project, !home && !tasks, canStart, system)));
        if (!waiting.length) pendingCards.innerHTML = '<p class="panel subtle">导入素材后，在这里确认开始构建。</p>';
        cards.replaceChildren(...shown.map(project => buildCard(project, !home && !tasks, canStart, system)));
        if (!shown.length) cards.innerHTML = '<a class="empty" href="'+(waiting.length?'#tasks':'#scan')+'">'+icon(waiting.length?'pulse':'plus',22)+
          (waiting.length?'请确认待构建任务':tasks?'导入素材，创建首个构建任务':'导入第一段视频或一组照片')+'</a>';
      }
    } catch (error) {
      if (sequence !== viewSequence) return;
      syncStatus.textContent = '扫描列表同步失败，正在重试。' + error.message;
      syncStatus.hidden = false;
    }
    if (sequence === viewSequence) timer = setTimeout(refresh, 2000);
  }
  cleanup = () => {clearTimeout(timer);stopShowcase();stopMonitor()};
  await refresh();
}

const guide = [
  '拍教室或寝室时，沿过道或房间四周缓慢走动，让相邻画面保留相同的桌椅、门窗或墙角。',
  '保持镜头和焦距一致，转弯前放慢，留出几张重叠的画面。',
  '拍小物体时绕一整圈，保持距离稳定，再从稍高的位置补拍。',
  '保持光线均匀。希望人物出现在场景里时，请让对方保持静止。',
];

function uploadFile(id, file, report) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', projectPath(id) + '/media?name=' + encodeURIComponent(file.name));
    xhr.responseType = 'json';
    xhr.upload.onprogress = event => report(event.loaded);
    xhr.onerror = () => reject(new Error('上传连接断开，可继续上传剩余素材。'));
    xhr.onload = () => {
      if (xhr.status === 201) resolve(xhr.response);
      else reject(new Error(xhr.response?.detail || '上传失败（' + xhr.status + '）'));
    };
    xhr.send(file);
  });
}

async function scan(sequence, id) {
  let draft = id ? await api(projectPath(id)) : null;
  if (sequence !== viewSequence) return;
  if (draft && draft.status !== 'draft') {
    location.hash = '#task/' + id;
    return;
  }
  app.innerHTML = '<div class="row"><h1>导入素材</h1><span class="subtle">01　选择素材　　 /　　 02　确认构建</span></div><div class="split"><section class="panel">' +
    '<label class="field">扫描名称<input id="scan-name" maxlength="80" placeholder="例如 书桌上的陶罐"></label>' +
    '<div class="preview"><label for="files">'+icon('upload',38)+'<span id="preview-text">拖入或选择视频、照片</span><small>单个文件最多 1 GiB · 最多 180 份素材</small></label>' +
    '<video id="preview" playsinline muted hidden></video><span class="timer" id="timer" hidden>00:00</span></div>' +
    '<div class="actions"><button id="camera">实时相机</button><button id="record" hidden>开始录制</button>' +
    '<button id="stop" hidden>停止录制</button><button id="snapshot" hidden>拍照</button>' +
    '<label class="button" for="files">选取视频或照片</label><input type="file" id="files" accept="image/*,video/*,.mkv" multiple hidden></div>' +
    '<p class="subtle section" id="selection"></p><progress id="upload-progress" max="100" hidden></progress>' +
    '<p id="upload-error" class="error" role="status"></p><button class="primary" id="submit">导入并选择构建精度</button></section>' +
    '<aside class="panel"><h2>拍摄引导</h2><p class="subtle">建议用后置摄像头以 1080p 录制，移动手机从多个位置拍摄。</p>' +
    '<ol class="guide">' + guide.map(tip => '<li>' + tip + '</li>').join('') + '</ol></aside></div>';
  const el = id => document.getElementById(id);
  const video = el('preview');
  const pending = [];
  let stream, recorder, objectURL, clock, uploading = false;
  const secureCamera = !!navigator.mediaDevices?.getUserMedia;
  el('camera').hidden = !secureCamera;
  
  if (draft) el('scan-name').value = draft.name;
  const updateSelection = () => {
    const stored = draft?.media.length || 0;
    el('selection').textContent = uploading ? '正在导入素材，请保持此页面打开。' :
      (stored ? '电脑已收到 ' + stored + ' 份。' : '') +
      (pending.length ? '待上传 ' + pending.length + ' 份素材。' : stored ? '点「导入素材」提交待确认。' : '可添加一个视频或多张照片。');
    el('submit').disabled = uploading || (!pending.length && !stored);
  };
  updateSelection();
  function stopStream() {
    if (recorder?.state === 'recording') recorder.stop();
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    clearInterval(clock);
    for (const id of ['record', 'stop', 'snapshot', 'timer']) el(id).hidden = true;
  }
  function previewFile(file) {
    if (objectURL) URL.revokeObjectURL(objectURL);
    objectURL = URL.createObjectURL(file);
    video.src = objectURL;
    video.controls = true;
    video.hidden = false;
  }
  function addFiles(files) {
    if (uploading || sequence !== viewSequence) return;
    for (const file of files) {
      const isVideo = file.type.startsWith('video/') || /\.(mp4|mov|m4v|webm|mkv|3gp)$/i.test(file.name);
      if (isVideo && draft?.media.some(media => media.kind === 'videos')) {
        toast('该项目已有一个已上传视频。');
        continue;
      }
      if (isVideo) {
        const previous = pending.findIndex(item => item.type.startsWith('video/') || /\.(mp4|mov|m4v|webm|mkv|3gp)$/i.test(item.name));
        if (previous >= 0) pending.splice(previous, 1);
        if (recorder?.state !== 'recording') {
          if (stream) stopStream();
          previewFile(file);
        }
      }
      pending.push(file);
    }
    updateSelection();
  }
  acceptDrop(files => {
    if (uploading || recorder?.state === 'recording') return toast('请等待上传或录制结束');
    if (pending.length + (draft?.media.length || 0) + files.length > 180) return toast('每个项目最多 180 份素材');
    addFiles(files);
    pulse(video.parentElement);
  });
  el('files').addEventListener('change', event => { addFiles(event.target.files); event.target.value = ''; });
  el('camera').onclick = async () => {
    if (stream || uploading) return;
    try {
      const opened = await navigator.mediaDevices.getUserMedia({
        video: {facingMode: {ideal:'environment'}, width:{ideal:1920}, height:{ideal:1080}, frameRate:{ideal:30}}, audio:false,
      });
      if (sequence !== viewSequence) { opened.getTracks().forEach(t => t.stop()); return; }
      stream = opened;
      video.removeAttribute('src');
      video.srcObject = stream;
      video.controls = false;
      video.hidden = false;
      await video.play();
      el('record').hidden = !window.MediaRecorder;
      el('snapshot').hidden = false;
    } catch (error) { toast('相机开启失败：' + error.message); }
  };
  el('snapshot').onclick = () => {
    if (!video.videoWidth) return;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    canvas.toBlob(blob => { if (blob) addFiles([new File([blob], Date.now() + '.jpg', {type:'image/jpeg'})]); }, 'image/jpeg', .9);
  };
  el('record').onclick = () => {
    try {
      const parts = [];
      let recordingError;
      for (const mimeType of ['video/webm;codecs=vp8', 'video/mp4', '']) {
        if (mimeType && !MediaRecorder.isTypeSupported(mimeType)) continue;
        try {
          recorder = new MediaRecorder(stream, mimeType ? {mimeType} : undefined);
          recorder.start(500);
          recordingError = null;
          break;
        } catch (error) { recordingError = error; }
      }
      if (recordingError) throw recordingError;
      recorder.onerror = event => {
        stopStream();
        toast(event.error?.message || '录制中断，请尝试系统相机。');
      };
      recorder.ondataavailable = event => { if (event.data.size) parts.push(event.data); };
      recorder.onstop = () => {
        if (sequence !== viewSequence || !parts.length) return;
        const type = recorder.mimeType || parts[0].type;
        stopStream();
        addFiles([new File(parts, 'spacecam-' + Date.now() + (type.includes('mp4') ? '.mp4' : '.webm'), {type})]);
      };
      const start = Date.now();
      el('timer').textContent = '00:00';
      clock = setInterval(() => {
        const seconds = Math.floor((Date.now() - start) / 1000);
        el('timer').textContent = [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2,'0')).join(':');
        if (seconds >= 120) recorder.stop();
      }, 250);
      el('timer').hidden = false;
      el('record').hidden = true;
      el('stop').hidden = false;
    } catch (error) { toast('网页录制启动失败，可选择本机视频。' + error.message); }
  };
  el('stop').onclick = () => { if (recorder?.state === 'recording') recorder.stop(); };
  el('submit').onclick = async () => {
    if (recorder?.state === 'recording') { toast('请先结束录像。'); return; }
    stopStream();
    uploading = true;
    updateSelection();
    el('upload-error').textContent = '';
    const bar = el('upload-progress');
    bar.hidden = false;
    bar.value = 0;
    try {
      const name = el('scan-name').value.trim() || '扫描 ' + dateLabel(Date.now());
      if (!draft) {
        draft = await api('/api/projects', 'POST', {name});
        if (sequence === viewSequence) history.replaceState(null, '', '#scan/' + draft.id);
      } else if (name !== draft.name) {
        draft = await api(projectPath(draft.id), 'PATCH', {name});
      }
      const total = pending.reduce((sum, file) => sum + file.size, 0);
      let sent = 0;
      while (pending.length && sequence === viewSequence) {
        const file = pending[0];
        draft.media.push(await uploadFile(draft.id, file, loaded => { bar.value = 100 * (sent + loaded) / total; }));
        sent += file.size;
        pending.shift();
      }
      if (sequence !== viewSequence) return;
      bar.value = 100;
      await api(projectPath(draft.id) + '/ready', 'POST');
      if (sequence === viewSequence) location.hash = '#task/' + draft.id;
    } catch (error) {
      if (sequence === viewSequence) el('upload-error').textContent = error.message;
    } finally {
      uploading = false;
      if (sequence === viewSequence) updateSelection();
    }
  };
  cleanup = () => {
    acceptDrop(null);
    stopStream();
    if (objectURL) URL.revokeObjectURL(objectURL);
  };
}

async function task(sequence, id) {
  const system = await connection();
  if (sequence !== viewSequence) return;
  let canStart = system.can_start_reconstruction;
  const stats=document.createElement('section');
  stats.className='panel section';stats.innerHTML=systemPanel();
  const measure = taskMetrics(projectPath(id));
  let timer,lastSnapshot,stopStats,stopCloud,previousProgress;
  const cloud=document.createElement('div');
  async function refresh() {
    clearTimeout(timer);
    try {
      const project = await api(projectPath(id));
      if (canStart === undefined) canStart = (await connection()).can_start_reconstruction;
      if (sequence !== viewSequence) return;
      const live = canStart ? await measure(project) : '';
      if (sequence !== viewSequence) return;
      if (project.status !== 'complete' && project.status !== 'draft') timer = setTimeout(refresh, 1500);
      const snapshot = project.updated_at + ':' + canStart + live + project.detail;
      if (lastSnapshot === snapshot) return;
      lastSnapshot = snapshot;
      const ready = project.status === 'ready';
      const failed = project.status === 'failed';
      const draft = project.status === 'draft';
      const phases = [['preparing','抽帧与整理'],['colmap','COLMAP 位姿'],['training',project.engine === 'brush' ? 'Brush 训练' : 'Splatfacto 训练'],['exporting','PLY 导出']];
      const phase = phases.findIndex(([key]) => key === (project.phase || project.status));
      app.innerHTML = '<h1>' + escapeHTML(project.name) + '</h1><section class="panel section">' +
        '<h2>' + projectStatus(project) + '</h2><p class="subtle">' +
        (ready ? '上传完成，电脑已收到 ' + project.media.length + ' 份素材。' + (canStart ? '点击下方按钮开始构建。' : '请在电脑端点击「开始构建」，此页会自动更新。') : escapeHTML(project.detail)) + '</p>' +
        (ready && canStart ? qualityInput(system)+'<button class="primary" id="start">'+icon('cube')+'开始构建</button>' : '') +
        (project.quality ? '<p class="subtle">所选精度 · ' + escapeHTML(project.quality === 'auto' ? '自动推荐' : system.qualities?.[project.quality]) + (project.priority?' · 画质优先':'') + '</p>' : '') +
        (draft ? '' : '<div class="build-meter ' + (project.status === 'complete' ? 'done' : ready || failed ? 'idle' : '') +
          '"><progress aria-label="重建进度" max="100"></progress><output></output></div>' + live + '<ol class="guide">' +
        phases.map(([, label], i) => '<li>' + label + ' · ' +
         (project.status === 'complete' || i < phase ? '已完成' : i === phase ? failed ? '已中断' : '处理中' : '等待') +
         '</li>').join('') + '</ol>' +
        scanReport(project) +
        (project.training_note ? '<p class="subtle">' + escapeHTML(project.training_note) + '</p>' : '') +
        (project.gpu?.used != null ? '<p class="subtle">GPU 显存 ' + Number(project.gpu.used) + ' / ' + Number(project.gpu.total) + ' MiB</p>' : '') +
        (project.ram ? '<p class="subtle">可用内存 ' + Number(project.ram.free) + ' / ' + Number(project.ram.total) + ' MiB</p>' : '') +
        (project.error ? '<p class="error">' + escapeHTML(project.error) + '</p>' : '')) +
        '<div class="actions section"><a class="button" href="#tasks">全部重建任务</a>' +
        (project.status === 'complete' ? '<a class="button primary" href="#view/' + id + '">浏览场景</a>' :
         failed && canStart ? '<button class="primary" id="start">重试</button>' :
         draft ? '<a class="button primary" href="#scan/' + id + '">继续添加素材</a>' : '') +
         (failed && project.needs_new_capture ? '<a class="button" href="#scan">新建扫描</a>' : '') +
         (ready || draft ? '' : '<a class="button" href="' + projectPath(id) + '/log" target="_blank" rel="noopener">查看日志</a>') +
        '</div></section>';
      meter(project, previousProgress);
      previousProgress = project.progress;
      if(['training','exporting','complete'].includes(project.status)) {
        app.append(cloud);
        if(!stopCloud)stopCloud=cloudPanel(cloud,projectPath(id)+'/sparse');
      }
      app.append(stats);
      if(!stopStats)stopStats=monitor(system,connection);
      document.querySelector('#start')?.addEventListener('click', event => {
        startReconstruction(id, event.currentTarget, () => { if (sequence === viewSequence) refresh(); });
      });
    } catch (error) {
      if (sequence !== viewSequence) return;
      lastSnapshot = undefined;
      app.innerHTML = '<p class="error">' + escapeHTML(error.message) + '</p>';
      timer = setTimeout(refresh, 4000);
    }
  }
  cleanup = () => {clearTimeout(timer);stopStats?.();stopCloud?.()};
  await refresh();
}

function scanReport(project) {
  if (!project.selected_frames || !project.registered_frames) return '';
  const total = Number(project.selected_frames);
  const used = Number(project.registered_frames);
  const rate = (100 * used / total).toFixed(1);
  const gaps = project.capture_gaps || [];
    const geometry = project.geometry;
    const split = geometry?.segments > 1;
  const intervals = gaps.map(([a,b]) => '<span>' + Number(a) + '–' + Number(b) + ' 秒</span>').join('');
  return '<section class="scan-report"><h3>相机定位 · ' + rate + '%</h3>' +
      '<p>选取 ' + total + ' 张画面，' + used + ' 张完成相机定位。</p>' +
      (project.excluded_poses?.length ? '<p>训练前已排除 ' + project.excluded_poses.length + ' 张机位突变的画面，原素材已保留。</p>' : '') +
      (split ? '<p>检测到 ' + Number(geometry.segments) + ' 段缺少可靠连接的轨迹。本次采用 ' +
        geometry.interval.map(Number).join('–') + ' 秒的连续片段，共 ' + Number(geometry.usable) + ' 帧。其余片段仍保留在原视频中。</p>' :
        (!geometry && project.pose_breaks?.length ? '<p>机位在 ' + project.pose_breaks.slice(0,6).map(Number).join('、') + ' 秒附近出现跳变。这些位置可能有重影，建议补拍连续过渡。</p>' : '')) +
      (geometry?.calibration ? '<p>跨视角校准 · ' + (geometry.calibration === 'accepted' ? '已采用优化机位' : '已保留初始机位') + '</p>' : '') +
      (project.subject_variant ? '<p>自动提取主体 · ' + Number(project.subject_variant.gaussians).toLocaleString('zh-CN') + ' 个高斯点。可在预览中切回完整场景。</p>' : '') +
      (geometry?.seeds ? '<p>多视角筛选保留 ' + Number(geometry.seeds).toLocaleString('zh-CN') + ' 个初始三维点' +
        (geometry.anchors ? '，其中 ' + Number(geometry.anchors).toLocaleString('zh-CN') + ' 个可用于深度约束' : '') + '。</p>' : '') +
    (project.coverage_partial ? '<p>局部重建，部分区域可能缺失。</p>' : '') +
    (gaps.length ? '<p>以下时段没有定位成功的画面</p><div class="intervals">' + intervals +
      '</div><p class="subtle">回看原视频。若这里有缺失，重拍时放慢转弯，保持门框、桌角等参照物在画面里。</p>' : '') +
    (project.gaussians ? '<p class="subtle">' + Number(project.gaussians).toLocaleString('zh-CN') +
      ' 个高斯点 · PLY ' + (Number(project.model_bytes) / 1048576).toFixed(1) + ' MiB</p>' : '') +
    '</section>';
}

function route(){
  const page=location.hash.slice(1).split('/')[0]||'home';
  changePage(page,renderPage);
}

async function renderPage() {
  cleanup();
  cleanup = () => {};
  const sequence = ++viewSequence;
  const [page, key, mode] = (location.hash.slice(1) || 'home').split('/');
  const id = /^[0-9a-f]{32}$/.test(key) ? key : null;
  pageStyle(page);
  app.replaceChildren();
  const loading=setTimeout(()=>{
    if(sequence===viewSequence&&!app.childElementCount)app.innerHTML='<p class="subtle">正在载入…</p>';
  },260);
  window.scrollTo(0, 0);
  try {
    if (page==='settings'){
      settings(app,toast);
      const system=await connection();
      if(sequence===viewSequence)cleanup=monitor(system,connection);
    }else if (page === 'scan') await scan(sequence, id);
    else if (page === 'task' && id) await task(sequence, id);
    else if (page === 'view') {
      const [{openViewer}, project] = await Promise.all([
        import('./viewer.js'), id ? api(projectPath(id)) : null,
      ]);
      if (sequence !== viewSequence) return;
      if (project && project.status !== 'complete') {
        location.hash = '#task/' + id;
        return;
      }
      const supportsTrack = project?.track_variant && (await connection()).supports_track;
      if (sequence !== viewSequence) return;
      const track = mode==='track' && supportsTrack;
      const subject = !!project?.subject_variant && (!mode || mode==='subject');
      const url = subject ? projectPath(id)+'/subject.ply' : track ? projectPath(id)+'/track.ply' : modelPath(id);
      const alternate = project?.subject_variant
        ? {href:'#view/'+id+(subject?'/full':'/subject'), label:subject?'完整场景':'查看主体'}
        : supportsTrack ? {href:'#view/'+id+(track?'':'/track'), label:track?'查看原版':'轨迹去浮影'} : null;
      cleanup = openViewer(app, project ? {
        coverId:id, tour: mode==='tour', subject, name: project.name+(subject?' · 主体':track?' · 去浮影副本':''), url, download: url + '?download=true',
        alternate,
        pose: projectPath(id) + '/view.json', partial: project.coverage_partial,
      } : {});
    } else await library(sequence, page === 'spaces' || page === 'tasks' ? page : 'home');
  } catch (error) {
    if (sequence === viewSequence) app.innerHTML = '<a class="button" href="#home">返回首页</a><p class="error">' + escapeHTML(error.message) + '</p>';
  } finally {clearTimeout(loading)}
}
// If an in-place installation replaced an older chunk, re-read index.html
// once at the same viewer route. Never refresh a capture/upload screen.
window.addEventListener('vite:preloadError', event => {
  if (!/^#view(?:\/|$)/.test(location.hash)) return;
  try {
    const key = 'spacecam:viewer-reload';
    const previous = Number(sessionStorage.getItem(key));
    if (previous > Date.now() - 60000) return;
    sessionStorage.setItem(key, String(Date.now()));
  } catch { return; }
  event.preventDefault();
  location.reload();
});
window.addEventListener('hashchange', route);
connection();
route();

import './style.css';
import './album.css';

const $ = id => document.getElementById(id);
const shelf = $('shelf');
let remote = false, base = '', sequence = 0, closeViewer, saved = [];
const database = new Promise((resolve, reject) => {
  const open = indexedDB.open('spacecam-album', 1);
  open.onupgradeneeded = () => {
    open.result.createObjectStore('cards', {keyPath:'id'});
    open.result.createObjectStore('models');
  };
  open.onsuccess = () => resolve(open.result);
  open.onerror = () => reject(open.error);
});

async function storage(mode, operation) {
  const db = await database;
  return new Promise((resolve, reject) => {
    const tx = db.transaction(['cards','models'], mode);
    const request = operation(tx.objectStore('cards'), tx.objectStore('models'));
    tx.oncomplete = () => resolve(request?.result);
    tx.onabort = () => reject(tx.error || Error('手机存储写入失败，请检查剩余空间。'));
  });
}
async function store(item, blob) {
  if (!blob.size || blob.size !== item.size) throw Error('模型文件不完整，请再试一次。');
  await storage('readwrite', (cards, files) => {
    files.put(blob, item.id);
    cards.put(item);
  });
  saved = [item, ...saved.filter(old => old.id !== item.id)];
}

function notice(text, error=false) {
  $('message').textContent = text;
  $('message').classList.toggle('error', error);
}
function problem(error) {
  notice(error.name === 'QuotaExceededError' ? '手机存储空间不足，请先清理空间。' : error.message, true);
}

function back() {
  if ($('preview').hidden) return false;
  ++sequence;
  closeViewer?.();
  closeViewer = null;
  $('preview').replaceChildren();
  $('preview').hidden = true;
  $('library').hidden = false;
  return true;
}
window.albumBack = back;

async function preview(item, online) {
  const source = base;
  const token = ++sequence;
  const path = source + '/api/projects/' + item.id;
  $('preview').hidden = false;
  $('library').hidden = true;
  $('preview').innerHTML = '<div class="wrap section"><button>← 相册</button>' +
    '<h2 class="section">正在读取模型</h2><p></p><progress max="100"></progress></div>';
  $('preview').querySelector('button').onclick = back;
  const abort = new AbortController();
  closeViewer = () => abort.abort();
  let openViewer, blob, view;
  try {
    // Android WebView can drop a long-lived response stream while Spark initializes.
    // Finish the transfer first and verify its size before handing it to the decoder.
    [{openViewer}, blob, view] = await Promise.all([
      import('./viewer.js'),
      online ? transfer(path + '/model.ply', percent => {
        if (sequence !== token) return;
        $('preview').querySelector('progress').value = percent;
        $('preview').querySelector('p').textContent = percent + '% · ' + (item.size/1048576).toFixed(1) + ' MiB';
      }, item.size, abort.signal) : storage('readonly', (_, files) => files.get(item.id)),
      online && item.pose ? fetchPart(path + '/view.json','json') : item.view,
    ]);
    if (!blob || !blob.size || blob.size !== item.size) throw Error('模型文件不完整，请重新读取。');
  } catch (error) {
    if (token !== sequence) return;
    back();
    throw error;
  }
  if (token !== sequence) return;
  closeViewer = openViewer($('preview'), {
    album:true, name:item.name, partial:item.partial, storageId:'album.radius.'+item.id,
    onCover: online ? null : async image => {
      if (!saved.includes(item)) throw Error();
      await storage('readwrite', cards => cards.put({...item,image}));
      item.image = image;
      if (!remote) {
        clear();
        saved.forEach(entry => card(entry,false));
      }
    },
    localFile:new File([blob],item.filename || item.id+'.ply'), savedPose:view, projectModel:online || item.fromPC,
  });
  $('preview').querySelector('a').onclick = event => {event.preventDefault(); back();};
}

function transfer(path, report, size, signal) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('GET', path);
    xhr.responseType = 'blob';
    xhr.timeout = 300000;
    signal?.addEventListener('abort', () => xhr.abort(), {once:true});
    xhr.onprogress = e => report(Math.min(100,Math.round(100*e.loaded/size)));
    xhr.onabort = () => reject(Error('已取消'));
    xhr.onerror = xhr.ontimeout = () => reject(Error('传输中断，请检查电脑连接。'));
    xhr.onload = () => xhr.status === 200 ? resolve(xhr.response) : reject(Error('下载失败，请重新连接电脑。'));
    xhr.send();
  });
}
async function fetchPart(path, type) {
  const result = await fetch(path,{cache:'no-store'});
  if (!result.ok) throw Error('电脑连接失败。请检查地址和网络，并打开 SpaceCam 4.1。');
  return result[type]();
}
async function download(item, button) {
  const path = base + '/api/projects/' + item.id;
  button.disabled = true;
  button.textContent = '准备中';
  try {
    const view = item.pose ? await fetchPart(path + '/view.json','json') : null;
    const image = item.cover ? await fetchPart(path + '/thumbnail.jpg','blob') : null;
    const blob = await transfer(path + '/model.ply', percent => {button.textContent = percent + '%';}, item.size);
    button.textContent = '保存中';
    await store({...item, view, image, fromPC:true, filename:item.id+'.ply', added:Date.now()}, blob);
    button.textContent = '已保存';
    notice('已保存「' + item.name + '」，在手机上可离线查看。');
  } catch (error) {
    button.disabled = false;
    button.textContent = '重试保存';
    problem(error);
  }
}
function remove(item) {
  const dialog = $('remove-dialog');
  dialog.querySelector('p').textContent = '从手机相册移除「' + item.name + '」？电脑模型和导入的原文件都会保留。';
  dialog.returnValue = '';
  dialog.onclose = async () => {
    if (dialog.returnValue !== 'delete') return;
    try {
      await storage('readwrite', (cards, files) => {files.delete(item.id); cards.delete(item.id);});
      saved = saved.filter(old => old.id !== item.id);
      showLocal();
    } catch (error) {problem(error);}
  };
  dialog.showModal();
}
const covers = [];
function clear() {
  for (const url of covers.splice(0)) URL.revokeObjectURL(url);
  shelf.replaceChildren();
}
function card(item, online) {
  const article = document.createElement('article');
  article.innerHTML = '<button class="cover"><b></b><span>▷ 浏览空间</span></button>' +
    '<footer><div><h2></h2><p></p></div><button></button></footer>';
  const cover = article.querySelector('.cover');
  cover.querySelector('b').textContent = online ? 'PLY' : item.filename.split('.').pop().toUpperCase();
  cover.setAttribute('aria-label', '浏览 ' + item.name);
  if (online ? item.cover : item.image) {
    const image = new Image();
    image.loading = 'lazy';
    image.alt = '';
    image.onerror = () => image.remove();
    if (online) image.src = base + '/api/projects/' + item.id + '/thumbnail.jpg';
    else {image.src = URL.createObjectURL(item.image); covers.push(image.src);}
    cover.prepend(image);
    cover.querySelector('b').hidden = true;
  }
  cover.onclick = () => preview(item, online).catch(problem);
  article.querySelector('h2').textContent = item.name;
  article.querySelector('p').textContent = new Date(item.created_at).toLocaleDateString('zh-CN') + ' · ' +
    (item.size/1048576).toFixed(1) + ' MiB' + (item.partial ? ' · 局部' : '');
  const action = article.querySelector('footer button');
  action.disabled = online && saved.some(old => old.id === item.id);
  action.textContent = online ? action.disabled ? '已保存' : '存到手机' : '移除';
  action.onclick = () => online ? download(item, action) : remove(item);
  shelf.append(article);
}
function tab(online) {
  ++sequence;
  remote = online;
  clear();
  $('local').setAttribute('aria-pressed', String(!online));
  $('pc').setAttribute('aria-pressed', String(online));
  $('connect').hidden = !online;
  notice('');
}
function showLocal() {
  tab(false);
  if (saved.length) {
    notice(saved.length + ' 个离线模型 · ' + (saved.reduce((n,item)=>n+item.size,0)/1048576).toFixed(1) + ' MiB');
    saved.forEach(item => card(item,false));
  } else {
    shelf.innerHTML = '<div class="empty"><svg viewBox="0 0 64 64" aria-hidden="true">' +
      '<path d="M32 4 57 17 32 31 7 17Z M7 17v29l25 14 25-14V17M32 31v29 M19 11l26 14v13"/></svg>' +
      '<h2>把空间带在身边</h2><p>从电脑保存扫描结果，或导入手机里的 PLY、SPLAT、KSPLAT、SPZ 高斯模型。保存后可离线浏览。</p>' +
      '<button>连接 SpaceCam 电脑</button></div>';
    shelf.querySelector('button').onclick = () => $('pc').click();
  }
}
async function connect() {
  const address = $('address').value.trim().replace(/^http:\/\//i,'').replace(/\/$/,'');
  if (!/^\d{1,3}(\.\d{1,3}){3}(:\d{1,5})?$/.test(address)) throw Error('请填写电脑端显示的 IPv4 地址，例如 192.168.1.10:8765。');
  const token = ++sequence;
  clear();
  notice('正在读取电脑相册…');
  const path = '/pc/' + address;
  try {
    const data = await fetchPart(path+'/api/album','json');
    if (token !== sequence) return;
    if (data.album !== 1 || !Array.isArray(data.items)) throw Error('请使用 SpaceCam 4.1 的相册地址。');
    base = path;
    localStorage.setItem('server',address);
    const items = data.items.filter(item => /^[a-f0-9]{32}$/.test(item.id));
    notice(items.length ? items.length + ' 个空间 · 点封面预览' : '电脑上还没有已完成的空间。');
    items.forEach(item => card(item,true));
  } catch(error) {
    if (token === sequence) notice('连接失败，请核对局域网地址并打开电脑端 SpaceCam 4.1。',true);
  }
}
$('import').onchange = async event => {
  const [file] = event.target.files;
  event.target.value = '';
  if (!file) return;
  if (!/\.(ply|splat|ksplat|spz)$/i.test(file.name)) return notice('请选择 PLY、SPLAT、KSPLAT 或 SPZ 高斯模型。',true);
  notice('正在导入…');
  try {
    // Copy the picker stream before Android revokes the temporary document permission.
    const blob = await new Response(file.stream()).blob();
    await store({id:crypto.randomUUID(),filename:file.name,name:file.name.replace(/\.[^.]+$/, ''),
      created_at:new Date().toISOString(),added:Date.now(),size:file.size},blob);
    showLocal();
  } catch (error) { problem(error); }
};
$('local').onclick = showLocal;
$('pc').onclick = () => {
  tab(true);
  if ($('address').value) connect().catch(problem);
};
$('connect').onsubmit = event => {event.preventDefault(); connect().catch(problem);};
$('address').value = localStorage.getItem('server') || '';
storage('readonly', cards=>cards.getAll()).then(items => {
  saved = items.sort((a,b)=>b.added-a.added);
  if (!remote) showLocal();
}).catch(problem);

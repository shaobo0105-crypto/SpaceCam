import {flight} from './cinema.js';
import {localPose} from './localPose.js';
import {frameBudget} from './budget.js';
import {installWalk} from './walk.js';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { SparkRenderer, SplatFileType, SplatMesh, dyno } from '@sparkjsdev/spark';

const LOCAL_FORMATS = {ply: SplatFileType.PLY, splat: SplatFileType.SPLAT,
  ksplat: SplatFileType.KSPLAT, spz: SplatFileType.SPZ};
const MIN_RADIUS = 10;
const FULL_RADIUS = 155;

function radiusModifier(origin, radius, cleanScale, hideBlack) {
  const { Gsplat } = dyno;
  return dyno.dynoBlock({ gsplat: Gsplat }, { gsplat: Gsplat }, ({ gsplat }) => new dyno.Dyno({
    inTypes: { splat: Gsplat, origin: 'vec3', radius: 'float', cleanScale: 'float', hideBlack:'float' },
    outTypes: { gsplat: Gsplat },
    inputs: { splat: gsplat, origin, radius, cleanScale, hideBlack },
    statements: ({ inputs, outputs }) => [`
      ${outputs.gsplat} = ${inputs.splat};
      if (${inputs.hideBlack} > 0.0 && all(lessThan(${inputs.splat}.rgba.rgb, vec3(0.004)))) {
        ${outputs.gsplat}.flags &= ~GSPLAT_FLAG_ACTIVE;
      }
      if (${inputs.cleanScale} > 0.0) {
        vec3 extent = ${inputs.splat}.scales / ${inputs.cleanScale};
        float longest = max(max(extent.x,extent.y),extent.z);
        float shortest = min(min(extent.x,extent.y),extent.z);
        float broad = smoothstep(0.013,0.058,longest);
        float thin = smoothstep(10.0,36.0,longest/max(shortest,0.000001)) * smoothstep(0.005,0.038,longest);
        float faint = 1.0 - smoothstep(0.09,0.44,${inputs.splat}.rgba.a);
        float artifact = max(broad,thin*0.75) * faint;
        ${outputs.gsplat}.rgba.a *= 1.0 - 0.96 * artifact;
        if (${outputs.gsplat}.rgba.a < 0.004) ${outputs.gsplat}.flags &= ~GSPLAT_FLAG_ACTIVE;
      }
      if (${inputs.radius} > 0.0) {
        float radialDistance = distance(${inputs.splat}.center, ${inputs.origin});
        if (radialDistance >= ${inputs.radius}) {
          ${outputs.gsplat}.flags &= ~GSPLAT_FLAG_ACTIVE;
        } else {
          ${outputs.gsplat}.rgba.a *= 1.0 - smoothstep(${inputs.radius} * 0.9, ${inputs.radius}, radialDistance);
        }
      }
    `],
  }).outputs);
}

export function openViewer(root, {name, url, download, alternate, subject = false, pose, partial, coverId, tour=false, album = false, localFile, savedPose, projectModel = false, storageId, onCover} = {}) {
  root.innerHTML = '<section class="viewer">' +
    '<div class="viewer-bar"><a class="button" href="#spaces">← ' + (album ? '相册' : '作品库') + '</a>' +
    '<h1 class="viewer-title"></h1><div class="actions">' +
    (album ? '' : '<label class="button" for="model-file">打开模型</label>' +
      '<button id="walk" aria-pressed="false" disabled>WASD 漫游</button><output id="walk-zoom" hidden>1×</output>') +
    '<input id="model-file" type="file" accept=".ply,.splat,.ksplat,.spz" hidden>' +
    (album?'':'<button id="cinema" hidden>自动漫游</button><button id="save-film" hidden>录制视频</button>') +
    '<button id="reset-view" disabled>重置视角</button><button id="fullscreen">全屏</button>' +
    (alternate ? '<a id="viewer-alternate" class="button" title="切换模型会回到初始机位。若副本缺少细节，可切回原始模型。"></a>' : '') +
    (download ? '<a id="viewer-download" class="button">下载 PLY</a>' : '') +
    '</div></div><div class="viewer-radius">' +
    '<label for="view-radius">显示半径</label>' +
    `<input id="view-radius" type="range" min="${MIN_RADIUS}" max="${FULL_RADIUS}" step="5" value="${FULL_RADIUS}" ` +
    'aria-describedby="radius-hint" aria-valuetext="不限" disabled>' +
    '<output id="radius-value" for="view-radius">不限</output>' +
    '<small id="radius-hint" hidden></small></div>' +
    '<div class="viewport" aria-label="交互式三维场景">' +
    '<div class="viewer-tools"><button id="black" aria-pressed="false" hidden>隐藏黑底</button>' +
    '<button id="cover" hidden>设为封面</button></div>' +
    (album?'':'<div class="performance"><output id="fps"></output><label>降噪与浮影 <input id="denoise" type="range" min="0" max="100" value="55"><output id="strength"></output></label></div>') +
    '<div class="tour"><button id="clean" aria-pressed="false" disabled>减弱浮影</button>' +
    '<button id="prev-pose" aria-label="上一个机位" hidden>‹</button><output id="pose-label" hidden></output>' +
    '<button id="next-pose" aria-label="下一个机位" hidden>›</button></div>' +
    '<div class="viewer-overlay" role="status"></div></div>' +
    (partial ? '<p class="viewer-controls">局部重建 · 仅显示成功匹配的范围</p>' : '') +
    '<p class="viewer-controls" id="viewer-help">拖动旋转 · 滚轮或双指缩放 · 右键拖动或双指平移</p></section>';

  const viewer = root.querySelector('.viewer');
  const host = viewer.querySelector('.viewport');
  const overlay = host.querySelector('.viewer-overlay');
  const title = viewer.querySelector('.viewer-title');
  const fullButton = viewer.querySelector('#fullscreen');
  const reset = viewer.querySelector('#reset-view');
  const radiusInput = viewer.querySelector('#view-radius');
  const radiusValue = viewer.querySelector('#radius-value');
  const radiusHint = viewer.querySelector('#radius-hint');
  title.textContent = name || '三维浏览';
  if (download) viewer.querySelector('#viewer-download').href = download;
  if (alternate) {
    const link = viewer.querySelector('#viewer-alternate');
    link.href = alternate.href;
    link.textContent = alternate.label;
  }
  overlay.textContent = url ? '正在载入场景…' : '打开本机的 PLY、SPLAT、KSPLAT 或 SPZ 模型。';
  const mobile = matchMedia('(pointer: coarse)').matches;
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({antialias: false, powerPreference: 'high-performance'});
  } catch {
    overlay.textContent = '浏览器未能启动 WebGL2，无法显示此场景。';
    return () => {};
  }

  renderer.setClearColor(0x070707);
  host.prepend(renderer.domElement);
  let landing;
  if(coverId&&!album&&url){
    landing=new Image();
    landing.className='landing-cover';
    landing.alt='';
    landing.draggable=false;
    landing.style.viewTransitionName='cover-'+coverId;
    landing.onerror=()=>landing.remove();
    landing.src='/api/projects/'+coverId+'/thumbnail.jpg';
    renderer.domElement.after(landing);
  }
  function reveal(){
    if(!landing?.isConnected)return;
    const image=landing;
    image.classList.add('leaving');
    setTimeout(()=>image.remove(),800);
  }
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(48, 1, 0.01, 500);
  camera.position.set(2, 1, 3);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.mouseButtons.RIGHT = THREE.MOUSE.PAN;
  controls.touches.ONE = THREE.TOUCH.ROTATE;
  controls.touches.TWO = THREE.TOUCH.DOLLY_PAN;
  let dirty = true;
  let renderScale=1;const budget=frameBudget();
  const fps=viewer.querySelector('#fps'),strength=viewer.querySelector('#strength'),denoise=viewer.querySelector('#denoise');
  let disposed = false;
  let model;
  let sequence = 0;
  let downloadAbort;
  let radiusKey;
  let referenceRadius;
  const walk = album ? null : installWalk(viewer, camera, controls, () => referenceRadius, () => { dirty = true; });
  const clipOrigin = dyno.dynoVec3(new THREE.Vector3());
  const clipRadius = dyno.dynoFloat(0);
  const cleanScale = dyno.dynoFloat(0);
  const clean = viewer.querySelector('#clean');
  const previous = viewer.querySelector('#prev-pose');
  const next = viewer.querySelector('#next-pose');
  const label = viewer.querySelector('#pose-label');
  const black = viewer.querySelector('#black');
  const hideBlack = dyno.dynoFloat(0);
  const cover = viewer.querySelector('#cover');
  const clipModifier = radiusModifier(clipOrigin, clipRadius, cleanScale, hideBlack);
  black.onclick = () => {
    hideBlack.value = 1 - hideBlack.value;
    black.setAttribute('aria-pressed', String(!!hideBlack.value));
    applyRadius();
  };
  if (onCover) cover.onclick = async () => {
    cover.disabled = true;
    try {
      // Capture WebGL before the drawing buffer is cleared.
      renderer.render(scene, camera);
      const canvas = document.createElement('canvas');
      canvas.width = 640;
      canvas.height = Math.round(640 / camera.aspect);
      canvas.getContext('2d').drawImage(renderer.domElement, 0, 0, canvas.width, canvas.height);
      const image = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.87));
      if (!image) throw Error();
      await onCover(image);
      cover.textContent = '已更新';
    } catch { cover.textContent = '保存失败'; }
    setTimeout(() => { cover.disabled = false; cover.textContent = '设为封面'; }, 1500);
  };
  let initialFov;
  let views = [];
  let poseIndex = -1;

  function jump(delta) {
    if (!views.length) return;
    if (poseIndex < 0 && delta < 0) poseIndex = 0;
    poseIndex = (poseIndex + delta + views.length) % views.length;
    const v = views[poseIndex];
    walk?.stop();
    controls.reset();
    camera.position.fromArray(v.position).applyMatrix4(model.matrixWorld);
    camera.fov = THREE.MathUtils.clamp(v.fov, 10, 105);
    camera.updateProjectionMatrix();
    const dir = new THREE.Vector3().fromArray(v.forward).transformDirection(model.matrixWorld);
    controls.target.copy(camera.position).addScaledVector(dir, referenceRadius * 0.32);
    controls.update();
    walk?.reset();
    label.textContent = '机位 ' + (poseIndex + 1) + ' / ' + views.length;
    dirty = true;
  }
  previous.onclick = () => jump(-1);
  next.onclick = () => jump(1);
  clean.onclick = () => {
    if(denoise){
      denoise.value=+denoise.value?0:55;
      denoise.oninput();return;
    }
    clean.setAttribute('aria-pressed', String(clean.getAttribute('aria-pressed') !== 'true'));
    applyRadius();
  };
  const movie=album?null:flight(viewer,camera,controls,walk,renderer,()=>{dirty=true});
  if(!album){
    denoise.value=localStorage.filterStrength??'55';
    clean.setAttribute('aria-pressed',String(+denoise.value>0));
    strength.value=denoise.value+'%';
    denoise.oninput=()=>{
      clean.setAttribute('aria-pressed',String(+denoise.value>0));
      strength.value=denoise.value+'%';
      localStorage.filterStrength=denoise.value;
      if(model)applyRadius();
    };
  }
  const spark = new SparkRenderer({renderer,minSortIntervalMs:album?0:12, onDirty: () => { dirty = true; }});
  scene.add(spark);

  function applyRadius() {
    const percent = radiusInput.valueAsNumber;
    const full = percent === FULL_RADIUS;
    radiusValue.value = full ? '不限' : percent + '%';
    radiusInput.setAttribute('aria-valuetext', full ? '不限' : percent + '% 相对半径');
    clipRadius.value = full ? 0 : referenceRadius * percent / 100;
    const amount=denoise?+denoise.value/100:Number(clean.getAttribute('aria-pressed')==='true');
    cleanScale.value = amount ? referenceRadius / (.45+amount) : 0;
    if(!album)spark.minAlpha=(1+amount*3)/255;
    model.updateVersion();
    dirty = true;
  }

  radiusInput.oninput = applyRadius;
  radiusInput.onchange = () => {
    if (!radiusKey) return;
    try { localStorage.setItem(radiusKey, radiusInput.value); } catch {}
  };

  function resize() {
    const width = host.clientWidth;
    const height = host.clientHeight;
    if (!width || !height) return;
    const limit = Math.sqrt((mobile ? 1000000 : 2600000) / (width * height));
    renderer.setPixelRatio(renderScale*Math.min(devicePixelRatio, mobile ? 1.25 : 1.75, limit));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    dirty = true;
  }
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  resize();

  function frame(mesh, capturedView) {
    mesh.updateMatrixWorld(true);
    const bounds = mesh.getBoundingBox(true).applyMatrix4(mesh.matrixWorld);
    if (bounds.isEmpty()) throw new Error('模型没有可显示的高斯。');
    let samples = [];
    const lit = [];
    const stride = Math.max(1, Math.floor(mesh.numSplats / 2048));
    const point = new THREE.Vector3();
    mesh.forEachSplat((index, center, scales, rotation, opacity, color) => {
      if (index % stride !== 0) return;
      samples.push(center.clone().applyMatrix4(mesh.matrixWorld));
      if (Math.max(color.r, color.g, color.b) >= 0.004) lit.push(samples.at(-1));
    });
    // Some standalone files contain an opaque black backdrop enclosing the subject.
    const backdrop = !capturedView && lit.length >= 50 && lit.length < samples.length * 0.65;
    black.hidden = !backdrop;
    hideBlack.value = Number(backdrop);
    black.setAttribute('aria-pressed', String(backdrop));
    if (backdrop) samples = lit;
    if (samples.length >= 25) {
      const trimmed = [0, 1, 2].map(axis => {
        const values = samples.map(sample => sample.getComponent(axis)).sort((a, b) => a - b);
        const margin = Math.floor(samples.length * 0.07);
        return [values[margin], values[values.length - 1 - margin]];
      });
      bounds.min.fromArray(trimmed.map(axis => axis[0]));
      bounds.max.fromArray(trimmed.map(axis => axis[1]));
    }
    const center = bounds.getCenter(new THREE.Vector3());
    const radius = Math.max(bounds.getSize(new THREE.Vector3()).length() / 2, 0.05);
    camera.fov = 48;
    const halfFov = THREE.MathUtils.degToRad(camera.fov / 2);
    const fitAngle = Math.min(halfFov, Math.atan(Math.tan(halfFov) * camera.aspect));
    let distance = radius / Math.sin(fitAngle) * 1.12;
    controls.target.copy(center);
    camera.position.copy(center).addScaledVector(new THREE.Vector3(0.95, 0.38, 1).normalize(), distance);
    if (capturedView) {
      camera.fov = THREE.MathUtils.clamp(capturedView.fov, 10, 105);
      camera.position.fromArray(capturedView.position).applyMatrix4(mesh.matrixWorld);
      const direction = new THREE.Vector3().fromArray(capturedView.forward).transformDirection(mesh.matrixWorld);
      distance = Math.max(radius * 0.15, point.copy(center).sub(camera.position).dot(direction));
      controls.target.copy(camera.position).addScaledVector(direction, distance);
      if (capturedView.target?.length === 3 && capturedView.target.every(Number.isFinite)) {
        controls.target.fromArray(capturedView.target).applyMatrix4(mesh.matrixWorld);
        distance = camera.position.distanceTo(controls.target);
        if (subject && capturedView.radius > 0) {
          const angle = THREE.MathUtils.degToRad(camera.fov / 2);
          const fit = Math.min(angle, Math.atan(Math.tan(angle) * camera.aspect));
          distance = capturedView.radius * 1.1 / Math.sin(fit);
          camera.position.copy(controls.target).addScaledVector(direction, -distance);
        }
      }
    }
    camera.near = Math.max(0.0001, radius / 1000);
    camera.far = distance + radius * 60;
    camera.updateProjectionMatrix();
    controls.minDistance = Math.min(distance * 0.25, radius * 0.035);
    controls.maxDistance = Math.max(radius * 10, distance * 8);
    controls.update();
    controls.saveState();
    dirty = true;
    // Use a scene-relative scale so distant outliers do not dominate the slider.
    const origin = capturedView ? camera.position : center;
    const distances = samples.map(sample => sample.distanceTo(origin)).sort((a, b) => a - b);
    const typicalDistance = distances[Math.floor((distances.length - 1) * 0.95)];
    return { origin, radius: Math.max(radius * 0.01, typicalDistance ?? radius) };
  }

  async function load({remoteURL, file}) {
    const current = ++sequence;
    movie?.stop();
    viewer.classList.remove('quiet');
    downloadAbort?.abort();
    downloadAbort = new AbortController();
    walk?.stop();
    reset.disabled = true;
    radiusInput.disabled = true;
    overlay.hidden = false;
    overlay.textContent = '正在载入场景…';
    let candidate;
    try {
      let options;
      let capturedView = savedPose;
      if (file) {
        const extension = file.name.split('.').pop().toLowerCase();
        if (!LOCAL_FORMATS[extension]) throw new Error('请选择兼容的 PLY、SPLAT、KSPLAT 或 SPZ。');
        if (!album && !savedPose && extension === 'ply') {
          capturedView = await localPose(file, downloadAbort.signal);
        }
        options = {stream: file.stream(), streamLength: file.size, fileType: LOCAL_FORMATS[extension]};
      } else {
        const signal = downloadAbort.signal;
        const [response, view] = await Promise.all([
          fetch(remoteURL, {signal}),
          pose ? fetch(pose, {signal}).then(r => r.ok ? r.json() : null).catch(() => null) : null,
        ]);
        capturedView = subject ? view?.subject : view;
        if (!response.ok || !response.body) throw new Error('模型下载失败（HTTP ' + response.status + '）。');
        options = {stream: response.body, streamLength: Number(response.headers.get('content-length')) || undefined,
          fileType: SplatFileType.PLY};
      }
      if (disposed || current !== sequence) return;
      candidate = new SplatMesh({
        ...options, raycast: false, maxSh: mobile ? 1 : 3, worldModifier: clipModifier,
        onProgress: event => {
          if (disposed || current !== sequence) return;
          const progress = event.total ? ' ' + Math.min(100, Math.round(100 * event.loaded / event.total)) + '%' : '';
          overlay.textContent = '正在载入场景…' + progress;
        },
      });
      await candidate.initialized;
      if (disposed || current !== sequence) {
        candidate.dispose();
        return;
      }
      if (!candidate.numSplats) throw new Error('模型没有可显示的高斯。');
      if (capturedView?.up?.length === 3 && capturedView.up.every(Number.isFinite)) {
        candidate.quaternion.setFromUnitVectors(new THREE.Vector3(...capturedView.up).normalize(), camera.up);
      } else if (remoteURL || projectModel || (!album && capturedView)) candidate.rotation.x = capturedView?.invert_up ? Math.PI / 2 : -Math.PI / 2;
      const framing = frame(candidate, capturedView);
      if (model) {
        scene.remove(model);
        model.dispose();
      }
      model = candidate;
      scene.add(model);
      clipOrigin.value.copy(framing.origin);
      referenceRadius = framing.radius;
      initialFov = camera.fov;
      walk?.reset(!(subject && remoteURL));
      if (walk) viewer.querySelector('#walk').disabled = false;
      clean.disabled = false;
      cover.hidden = !onCover;
      views = capturedView?.views || [];
      poseIndex = -1;
      label.textContent = '实拍机位';
      previous.hidden = next.hidden = label.hidden = !views.length;
      radiusKey = storageId || (remoteURL ? 'spacecam.radius:' + remoteURL : null);
      let savedRadius = FULL_RADIUS;
      if (radiusKey) {
        try { savedRadius = Number(localStorage.getItem(radiusKey) ?? FULL_RADIUS); } catch {}
      }
      radiusInput.value = String(Number.isFinite(savedRadius) && savedRadius >= MIN_RADIUS && savedRadius <= FULL_RADIUS
        ? savedRadius : FULL_RADIUS);
      radiusHint.textContent = capturedView ? '从初始拍摄位置量起 · 相对距离' : '从模型中心量起 · 相对距离';
      radiusHint.hidden = false;
      radiusInput.title=radiusHint.textContent;
      applyRadius();
      if (file && !album) {
        title.textContent=file.name;
        const down=viewer.querySelector('#viewer-download');
        if(down)down.hidden=true;
        const variant=viewer.querySelector('#viewer-alternate');
        if(variant)variant.hidden=true;
      }
      overlay.hidden = true;
      reset.disabled = false;
      radiusInput.disabled = false;
      movie?.begin(model,views,referenceRadius,tour && !!remoteURL);
      reveal();
    } catch (error) {
      candidate?.dispose();
      if (disposed || current !== sequence) return;
      reveal();
      overlay.textContent = error.message || '无法解析模型。';
      reset.disabled = !model;
      radiusInput.disabled = !model;
    }
  }

  let first=0,frames=0,previousFrame=0;
  renderer.setAnimationLoop(time => {
    if(disposed||document.hidden)return;
    movie?.tick(time);
    walk?.tick(time);
    const changed=controls.update();
    const filming=movie?.recording();
    if(model&&!album){
      const scale=budget(time,changed||dirty,filming);
      if(renderScale!==scale){renderScale=scale;resize()}
      if(time-previousFrame>450&&frames+first>0){fps.value='';first=0;frames=0}
    }
    if(!dirty&&!changed&&!filming)return;
    dirty=false;
    renderer.render(scene,camera);
    if(fps&&model){
      if(!first)first=time;previousFrame=time;frames++;
      if(time-first>800){fps.value=Math.round(1000*frames/(time-first))+' FPS';first=time;frames=0}
    }
  });
  const contextLost = event => {
    event.preventDefault();
    overlay.hidden = false;
    overlay.textContent = '图形上下文已丢失，请重新打开场景。';
  };
  renderer.domElement.addEventListener('webglcontextlost', contextLost);
  reset.onclick = () => {
    walk?.stop();
    controls.reset();
    if (poseIndex >= 0 || camera.fov !== initialFov) {
      camera.fov = initialFov;
      camera.updateProjectionMatrix();
      label.textContent = '实拍机位';
      poseIndex = -1;
    }
    walk?.reset();
    dirty = true;
  };
  const updateFullscreen = () => {
    const full = document.fullscreenElement === viewer || viewer.classList.contains('viewer-fixed');
    fullButton.textContent = full ? '退出全屏' : '全屏';
    resize();
  };
  document.addEventListener('fullscreenchange', updateFullscreen);
  const exitCover = event => {
    if (event.key === 'Escape' && viewer.classList.contains('viewer-fixed')) {
      viewer.classList.remove('viewer-fixed');
      updateFullscreen();
    }
  };
  document.addEventListener('keydown', exitCover);
  fullButton.onclick = async () => {
    if (document.fullscreenElement === viewer) await document.exitFullscreen();
    else if (viewer.classList.contains('viewer-fixed')) viewer.classList.remove('viewer-fixed');
    else {
      try { await viewer.requestFullscreen(); }
      catch { viewer.classList.add('viewer-fixed'); }
    }
    updateFullscreen();
  };
  viewer.querySelector('#model-file').onchange = event => {
    const [file] = event.target.files;
    event.target.value = '';
    if (file) void load({file});
  };
  if (localFile) void load({file:localFile});
  else if (url) void load({remoteURL: url});
  return () => {
    disposed = true;
    downloadAbort?.abort();
    document.removeEventListener('fullscreenchange', updateFullscreen);
    document.removeEventListener('keydown', exitCover);
    if (document.fullscreenElement === viewer) document.exitFullscreen().catch(() => {});
    renderer.domElement.removeEventListener('webglcontextlost', contextLost);
    renderer.setAnimationLoop(null);
    observer.disconnect();
    movie?.dispose();
    walk?.dispose();
    controls.dispose();
    model?.dispose();
    spark.dispose();
    renderer.dispose();
    renderer.forceContextLoss();
  };
}

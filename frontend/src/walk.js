import {Vector3, MathUtils} from 'three';

// Keep the orbit pivot in front of the eye when returning to orbit mode.
export function installWalk(viewer, camera, controls, sceneScale, invalidate = () => {}) {
  const canvas = controls.domElement;
  const button = viewer.querySelector('#walk');
  const help = viewer.querySelector('#viewer-help');
  const orbitHelp = help.textContent;
  const zoom = viewer.querySelector('#walk-zoom');
  const abort = new AbortController();
  const listen = (target, event, fn, options) =>
    target.addEventListener(event, fn, {...options, signal: abort.signal});
  const pressed = new Set();
  const direction = new Vector3(), step = new Vector3();
  const up = new Vector3(0, 1, 0);
  const down = code => Number(pressed.has('Key' + code));
  let active = false, drag, lastTime, baseFov;

  function stop() {
    pressed.clear();
    lastTime = undefined;
    if (drag && canvas.hasPointerCapture(drag.id)) canvas.releasePointerCapture(drag.id);
    drag = null;
  }
  function toggle(enable) {
    stop();
    active = enable;
    // Drain any remaining orbit inertia once, before switching input methods.
    controls.enableDamping = false;
    controls.update();
    controls.enableDamping = true;
    controls.enabled = !active;
    button.setAttribute('aria-pressed', String(active));
    button.textContent = active ? '退出漫游' : 'WASD 漫游';
    zoom.hidden = !active;
    viewer.classList.toggle('walking', active);
    help.textContent = active ?
      'W 跟随视线 · 拖动转向 · Q 降 / E 升 · Shift 快 / Ctrl 慢 · 滚轮缩放 · R 重置 · Esc 环绕' : orbitHelp;
  }
  listen(button, 'click', () => toggle(!active));
  listen(window, 'keydown', e => {
    if (!active || e.isComposing || e.metaKey || e.altKey) return;
    if (e.key === 'Escape') { toggle(false); return; }
    if (e.target.matches?.('input:not([type=range]),textarea,select,[contenteditable=true]')) return;
    if (e.code === 'KeyR' && !e.ctrlKey && !e.repeat) viewer.querySelector('#reset-view').click();
    if (/^(Key[WASDQE]|ShiftLeft|ShiftRight|ControlLeft|ControlRight)$/.test(e.code)) {
      e.preventDefault();
      if (!pressed.size) lastTime = performance.now();
      pressed.add(e.code);
    }
  });
  listen(window, 'keyup', e => {
    if (pressed.has(e.code)) tick(performance.now());
    pressed.delete(e.code);
  });
  listen(window, 'blur', stop);
  listen(document, 'visibilitychange', stop);
  listen(canvas, 'pointerdown', e => {
    if (!active || e.button !== 0 || drag) return;
    canvas.setPointerCapture(e.pointerId);
    drag = {id:e.pointerId, x:e.clientX, y:e.clientY};
  });
  listen(canvas, 'lostpointercapture', e => { if (drag?.id === e.pointerId) drag = null; });
  listen(canvas, 'pointermove', e => {
    if (!active || drag?.id !== e.pointerId) return;
    const sensitivity = MathUtils.degToRad(camera.fov) / Math.max(canvas.clientHeight, 1);
    direction.subVectors(controls.target, camera.position);
    const distance = direction.length();
    const yaw = Math.atan2(direction.x, -direction.z) + (e.clientX - drag.x) * sensitivity;
    const pitch = MathUtils.clamp(Math.asin(MathUtils.clamp(direction.y / distance, -1, 1))
      - (e.clientY - drag.y) * sensitivity, -1.54, 1.54);
    direction.set(Math.sin(yaw)*Math.cos(pitch), Math.sin(pitch), -Math.cos(yaw)*Math.cos(pitch));
    controls.target.copy(camera.position).addScaledVector(direction, distance);
    drag.x = e.clientX;
    drag.y = e.clientY;
  });
  listen(canvas, 'wheel', e => {
    if (!active || e.ctrlKey || !e.deltaY) return;
    e.preventDefault();
    const delta = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 600 : 1);
    const factor = MathUtils.clamp(Math.tan(MathUtils.degToRad(baseFov / 2)) /
      Math.tan(MathUtils.degToRad(camera.fov / 2)) * Math.exp(MathUtils.clamp(-delta * 0.002, -0.5, 0.5)), 0.5, 5);
    camera.fov = MathUtils.clamp(MathUtils.radToDeg(2 * Math.atan(Math.tan(MathUtils.degToRad(baseFov/2))/factor)), 5, 115);
    camera.updateProjectionMatrix();
    zoom.textContent = (Math.tan(MathUtils.degToRad(baseFov/2))/Math.tan(MathUtils.degToRad(camera.fov/2))).toFixed(2) + '×';
    invalidate();
  }, {passive:false});
  function tick(time) {
    if (!active) return;
    const dt = MathUtils.clamp((time - (lastTime ?? time)) / 1000, 0, 0.08);
    lastTime = time;
    if (!pressed.size) return;
    direction.subVectors(controls.target, camera.position).normalize();
    step.crossVectors(direction, up).normalize().multiplyScalar(down('D') - down('A'));
    step.addScaledVector(direction, down('W') - down('S')).y += down('E') - down('Q');
    const boost = pressed.has('ShiftLeft') || pressed.has('ShiftRight');
    const slow = pressed.has('ControlLeft') || pressed.has('ControlRight');
    step.normalize().multiplyScalar(dt * sceneScale() * 0.13 * (slow ? 0.25 : boost ? 3 : 1));
    camera.position.add(step);
    controls.target.add(step);
  }
  return {stop, tick, reset(start = false) {
    stop();
    baseFov = camera.fov;
    zoom.textContent = '1×';
    if (start) toggle(true);
  }, dispose() { stop(); abort.abort(); }};
}

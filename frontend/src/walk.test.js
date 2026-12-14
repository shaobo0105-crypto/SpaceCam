import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Vector3} from 'three';
import {installWalk} from './walk.js';

test('walk orientation, time step, boost, blur, escape and disposal', () => {
  globalThis.window = new EventTarget();
  globalThis.document = new EventTarget();
  const button = Object.assign(new EventTarget(), {setAttribute() {}});
  const viewer = {classList:{toggle() {}}, querySelector: id => id === '#walk' ? button : {}};
  const camera = {position:new Vector3(),fov:60,updateProjectionMatrix(){}};
  const controls = {domElement:new EventTarget(),target:new Vector3(0,0,-1),update(){}};
  const walk = installWalk(viewer,camera,controls,()=>10);
  const event = (type,code,key) => window.dispatchEvent(Object.assign(new Event(type),{code,key}));
  walk.reset(true);
  assert.equal(controls.enabled,false);
  const hold = (...codes) => {
    for (const code of codes) event('keydown',code);
    walk.tick(1000);
    const start = camera.position.clone();
    walk.tick(1050);
    window.dispatchEvent(new Event('blur'));
    return camera.position.clone().sub(start);
  };
  const step = hold('KeyW');
  assert.ok(step.z < 0 && Math.abs(step.length()-0.065) < 1e-8);
  assert.ok(hold('KeyS').add(step).length()<1e-8);
  assert.ok(hold('KeyD').x>0 && hold('KeyA').x<0);
  assert.ok(hold('KeyQ').y<0 && hold('KeyE').y>0);
  assert.ok(Math.abs(hold('KeyW','KeyD').length()-step.length())<1e-8);
  assert.ok(Math.abs(hold('ShiftLeft','KeyW').length()-step.length()*3)<1e-8);
  for (const y of [-4, 4]) {
    const look = new Vector3(2,y,-1).normalize();
    controls.target.copy(camera.position).add(look);
    assert.ok(hold('KeyW').normalize().distanceTo(look)<1e-8);
    assert.ok(hold('KeyS').normalize().distanceTo(look.negate())<1e-8);
    assert.ok(Math.abs(hold('ControlLeft','KeyD').length()-step.length()/4)<1e-8);
  }
  const eye = camera.position.clone();
  controls.domElement.dispatchEvent(Object.assign(new Event('wheel'), {deltaY:-100}));
  assert.ok(camera.fov < 60 && camera.position.equals(eye));
  assert.ok(Math.abs(hold('KeyW').length()-step.length())<1e-8);
  const stopped = camera.position.clone();
  walk.tick(1100);
  walk.tick(1200);
  assert.ok(camera.position.equals(stopped));
  event('keydown','Escape','Escape');
  assert.equal(controls.enabled,true);
  assert.equal(hold('KeyW').length(),0);
  walk.dispose();
  button.dispatchEvent(new Event('click'));
  assert.equal(controls.enabled,true);
});

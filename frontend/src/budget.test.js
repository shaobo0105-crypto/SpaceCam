import {test} from 'node:test';
import assert from 'node:assert/strict';
import {frameBudget} from './budget.js';
test('motion budget, rest, lock, and fast refresh',()=>{
  const budget=frameBudget();
  let scale;
  for(let t=0;t<3000;t+=33)scale=budget(t,true);
  assert.equal(scale,.65);
  assert.equal(budget(3400,false),1);
  for(let t=3500;t<5000;t+=13)assert.equal(budget(t,true),1);
  for(let t=5200;t<8000;t+=40)assert.equal(budget(t,true,true),1);
});

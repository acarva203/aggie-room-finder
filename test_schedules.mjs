import test from 'node:test';
import assert from 'node:assert/strict';
import {setImmediate,setTimeout} from 'node:timers/promises';
import {Schedules} from './public/schedules.mjs';

const day='2027-01-06';
const rows={'1060':'1'.repeat(76)};
function response(data=rows,headers={}){
  return Response.json(data,{headers:{
    'X-Schedule-Expires':String(Math.floor(Date.now()/1000)+300),...headers
  }});
}

test('a search adopts in-flight preloads, keeps the limit and reuses the full day',async t=>{
  const queue=new Schedules();
  const requests=[];
  t.mock.method(globalThis,'fetch',(url,{priority})=>new Promise(resolve=>{
    requests.push({url,priority,resolve});
  }));
  const codes=['A','B','C','D','E','F'];
  queue.load(day,codes);
  assert.equal(requests.length,0);
  await setTimeout(330);
  assert.equal(requests.length,5);
  assert.ok(requests.every(r=>r.priority==='low'));
  const results=new Map();
  queue.load(day,codes,(code,data)=>results.set(code,data));
  assert.equal(requests.length,5);
  requests[0].resolve(response());
  await setImmediate();
  assert.equal(requests.length,6);
  assert.equal(requests[5].priority,'auto');
  for(const r of requests.slice(1)) r.resolve(response());
  await setImmediate();
  assert.deepEqual([...results.keys()],codes);
  for(const code of codes) assert.deepEqual(queue.get(day,code),rows);
  queue.load(day,codes);
  assert.equal(queue.waiting.length,0);
  assert.equal(requests.length,6);
});

test('changing day or building cancels work and ignores late responses',async t=>{
  const queue=new Schedules();
  const requests=[];
  t.mock.method(globalThis,'fetch',(url,{signal})=>new Promise(resolve=>{
    requests.push({signal,resolve});
  }));
  const results=[];
  const receive=code=>results.push(code);
  queue.load(day,['A','B'],receive);
  queue.load(day,['B'],receive);
  assert.ok(requests[0].signal.aborted);
  assert.ok(!requests[1].signal.aborted);
  const next='2027-01-07';
  queue.load(next,['B','C'],receive);
  assert.ok(requests[1].signal.aborted);
  for(const r of requests.slice(0,3)) r.resolve(response());
  await setImmediate();
  queue.stop();
  assert.ok(requests[3].signal.aborted);
  requests[3].resolve(response());
  await setImmediate();
  assert.deepEqual(results,['B']);
  assert.equal(queue.get(day,'B'),undefined);
  assert.equal(queue.get(next,'C'),undefined);
  assert.deepEqual(queue.get(next,'B'),rows);
});

test('an edge hit retains only the remaining seconds, even with a slow client clock',async t=>{
  const queue=new Schedules();
  let now=Date.UTC(2027,0,6);
  t.mock.method(Date,'now',()=>now);
  t.mock.method(globalThis,'fetch',async()=>response(rows,{
    'Date':new Date(now).toUTCString(),'Age':'216'
  }));
  queue.load(day,['A'],()=>{});
  await setImmediate();
  assert.deepEqual(queue.get(day,'A'),rows);
  now+=83000;
  assert.deepEqual(queue.get(day,'A'),rows);
  now+=1000;
  assert.equal(queue.get(day,'A'),undefined);
});

test('failed or unreadable preloads can be retried on submit',async t=>{
  const queue=new Schedules();
  const replies=[new Response(null,{status:502}),response({'1060':'1'}),response(),response()];
  t.mock.method(globalThis,'fetch',async()=>replies.shift());
  queue.load(day,['A','B']);
  await setTimeout(330);
  assert.equal(queue.get(day,'A'),undefined);
  assert.equal(queue.get(day,'B'),undefined);
  const results=new Map();
  queue.load(day,['A','B'],(code,data)=>results.set(code,data));
  await setImmediate();
  assert.deepEqual([...results.values()],[rows,rows]);
  assert.equal(replies.length,0);
});

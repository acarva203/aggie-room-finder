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

function snapshot(buildings, date=day, expires=Math.floor(Date.now()/1000)+300){
  return response({date,expires,buildings},{'X-Schedule-Expires':String(expires)});
}

test('today uses one immediate request and a single render for all buildings',async t=>{
  const queue=new Schedules(day);
  const codes=Array.from({length:29},(_,i)=>'B'+i);
  const calls=[];
  let resolve;
  t.mock.method(globalThis,'fetch',url=>new Promise(done=>{
    calls.push(url);
    resolve=done;
  }));
  queue.load(day,codes);
  assert.deepEqual(calls,['/api/today']);
  let paints=0;
  queue.load(day,codes,()=>paints++);
  resolve(snapshot(Object.fromEntries(codes.map(code=>[code,rows]))));
  await setImmediate();
  assert.equal(paints,1);
  for(const code of codes) assert.deepEqual(queue.get(day,code),rows);
  queue.load(day,codes);
  assert.deepEqual(calls,['/api/today']);
});

test('a partial snapshot requests only missing or unreadable buildings',async t=>{
  const queue=new Schedules(day);
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return url==='/api/today' ? snapshot({A:rows,B:{'1060':'0'}}) : response();
  });
  queue.load(day,['A','B','C'],()=>{});
  await setImmediate();
  assert.deepEqual(calls,['/api/today',...['B','C'].map(c=>'/api/schedule?building='+c+'&date='+day)]);
  for(const code of ['A','B','C']) assert.deepEqual(queue.get(day,code),rows);
});

test('expired, wrong-day and offline snapshots fall back without retrying the bundle',async t=>{
  const stale={'1060':'0'.repeat(76)};
  const invalid=[snapshot({A:stale},day,1),snapshot({A:stale},'2027-01-05'),new Response(null,{status:503})];
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return url==='/api/today' ? invalid.shift() : response();
  });
  for(let i=0;i<3;i++){
    const queue=new Schedules(day);
    queue.load(day,['A'],()=>{});
    await setImmediate();
    assert.deepEqual(queue.get(day,'A'),rows);
    assert.deepEqual(calls.splice(0),['/api/today','/api/schedule?building=A&date='+day]);
  }
});

test('leaving today cancels the snapshot and preserves the new date',async t=>{
  const queue=new Schedules(day);
  const next='2027-01-07';
  const calls=[];
  let pending,signal;
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    calls.push(url);
    if(url!=='/api/today') return response();
    signal=options.signal;
    return new Promise(resolve=>pending=resolve);
  });
  queue.load(day,['A']);
  queue.load(next,['A'],()=>{});
  assert.ok(signal.aborted);
  pending(snapshot({A:rows}));
  await setImmediate();
  assert.equal(queue.get(day,'A'),undefined);
  assert.deepEqual(queue.get(next,'A'),rows);
  assert.deepEqual(calls,['/api/today','/api/schedule?building=A&date='+next]);
});

const campusCodes=Array.from({length:29},(_,i)=>'B'+i);
const fullCampus=data=>Object.fromEntries(campusCodes.map(code=>[code,data]));

test('the rolling week shares one request per day across a DST change',async t=>{
  const queue=new Schedules('2027-03-12');
  const urls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    urls.push(url);
    const selected=new URL(url,'https://example.com').searchParams.get('date');
    return snapshot(fullCampus(rows),selected);
  });
  for(let n=13;n<=19;n++){
    const selected='2027-03-'+n;
    await queue.load(selected,campusCodes,()=>{});
    assert.equal(urls.at(-1),'/api/day?date='+selected);
  }
  assert.equal(urls.length,7);
  assert.deepEqual(queue.get('2027-03-13','B1'),rows);
  assert.deepEqual(queue.get('2027-03-19','B28'),rows);
  queue.load('2027-03-20',campusCodes);
  assert.equal(queue.bundleURL('2027-03-20'),null);
  queue.stop();
});

test('future snapshots remain usable past five minutes and expire at 24 hours',async t=>{
  const queue=new Schedules(day);
  const selected='2027-01-13';
  let now=Date.UTC(2027,0,6,14);
  t.mock.method(Date,'now',()=>now);
  const booked={'1060':'0'.repeat(76)};
  let calls=0;
  t.mock.method(globalThis,'fetch',async ()=>snapshot(fullCampus(++calls===1?rows:booked),selected,now/1000+86400));
  await queue.load(selected,campusCodes,()=>{});
  now+=86400000-1;
  await queue.load(selected,campusCodes,()=>{});
  assert.equal(calls,1);
  assert.deepEqual(queue.get(selected,'B0'),rows);
  now++;
  assert.equal(queue.get(selected,'B0'),undefined);
  await queue.load(selected,campusCodes,()=>{});
  assert.deepEqual(queue.get(selected,'B0'),booked);
  assert.equal(calls,2);
});

test('today has a five-minute ceiling even when a header permits a day',async t=>{
  const queue=new Schedules(day);
  let now=Date.UTC(2027,0,6,14);
  t.mock.method(Date,'now',()=>now);
  t.mock.method(globalThis,'fetch',async ()=>snapshot(fullCampus(rows),day,now/1000+86400));
  await queue.load(day,campusCodes,()=>{});
  now+=299999;
  assert.deepEqual(queue.get(day,'B0'),rows);
  now++;
  assert.equal(queue.get(day,'B0'),undefined);
});

test('a new Pacific date discards its forecast while later dates stay cached',async t=>{
  const queue=new Schedules(day);
  const tomorrow='2027-01-07',later='2027-01-08';
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    const selected=url==='/api/today'?tomorrow:url.split('=')[1];
    return snapshot(fullCampus(rows),selected,Math.floor(Date.now()/1000)+86400);
  });
  await queue.load(tomorrow,campusCodes,()=>{});
  await queue.load(later,campusCodes,()=>{});
  queue.updateToday(tomorrow);
  assert.equal(queue.get(tomorrow,'B0'),undefined);
  assert.deepEqual(queue.get(later,'B0'),rows);
  await queue.load(tomorrow,campusCodes,()=>{});
  assert.equal(calls.at(-1),'/api/today');
});

test('an individual future building keeps its original deadline across cache hits',async t=>{
  const queue=new Schedules(day);
  let now=Date.UTC(2027,0,6,14);
  const expires=now/1000+60000;
  t.mock.method(Date,'now',()=>now);
  t.mock.method(globalThis,'fetch',async ()=>response(rows,{'X-Schedule-Expires':String(expires)}));
  queue.load('2027-01-18',['A'],()=>{});
  await setImmediate();
  now+=59999999;
  assert.deepEqual(queue.get('2027-01-18','A'),rows);
  now++;
  assert.equal(queue.get('2027-01-18','A'),undefined);
});

test('individual lookups retry a stale response once and never display expired slots',async t=>{
  const queue=new Schedules(day);
  const selected='2027-01-07';
  const requests=[];
  const booked={'1060':'0'.repeat(76)};
  t.mock.method(globalThis,'fetch',async (url,{cache})=>{
    requests.push(cache);
    return cache==='reload' && url.includes('building=A') ? response(booked)
      : response(rows,{'X-Schedule-Expires':'1'});
  });
  const results=new Map();
  queue.load(selected,['A','B'],(code,data)=>results.set(code,data));
  await setImmediate();
  assert.deepEqual(requests,['default','default','reload','reload']);
  assert.deepEqual(results.get('A'),booked);
  assert.equal(results.get('B'),null);
  assert.equal(queue.get(selected,'B'),undefined);
});

test('100 tabs make one staggered retry each on outage, without a building storm',async t=>{
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return new Response(null,{status:503});
  });
  const queues=Array.from({length:100},()=>new Schedules(day));
  let failures=0;
  await Promise.all(queues.map(q=>q.load(day,campusCodes,(code,data,missing)=>{
    assert.deepEqual(missing,campusCodes);
    failures++;
  })));
  assert.equal(failures,100);
  assert.equal(calls.length,200);
  assert.equal(calls.filter(url=>url==='/api/today').length,100);
  assert.equal(calls.filter(url=>url==='/api/day?date='+day).length,100);
  assert.ok(queues.every(q=>!q.cache.size && !q.active.size && !q.waiting.length));
});

test('one retry can recover the whole day and supports a synchronous render',async t=>{
  const q=new Schedules(day);
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return url==='/api/today' ? new Response(null,{status:503}) : snapshot(fullCampus(rows));
  });
  const render=()=>{
    const pending=campusCodes.filter(code=>!q.get(day,code));
    if(pending.length) q.load(day,pending,render);
    else q.stop();
  };
  await q.load(day,campusCodes,render);
  assert.equal(calls.length,2);
  assert.equal(q.cache.size,29);
  assert.equal(q.bundle,null);
});

test('large gaps remain unverified and can be retried without 10 building requests',async t=>{
  const q=new Schedules(day);
  const calls=[];
  let failed;
  const partial=Object.fromEntries(campusCodes.slice(0,19).map(code=>[code,rows]));
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return snapshot(calls.length===1?partial:fullCampus(rows));
  });
  await q.load(day,campusCodes,(code,data,missing)=>{failed=missing});
  assert.deepEqual(failed,campusCodes.slice(19));
  assert.equal(q.cache.size,19);
  assert.equal(calls.length,1);
  await q.load(day,campusCodes,()=>{});
  assert.equal(q.cache.size,29);
  assert.deepEqual(calls,['/api/today','/api/today']);
});

test('failed preloads do not retry or issue building lookups',async t=>{
  const q=new Schedules(day);
  let requests=0;
  t.mock.method(globalThis,'fetch',async()=>{
    requests++;
    return new Response(null,{status:503});
  });
  await q.load(day,campusCodes);
  assert.equal(requests,1);
  assert.equal(q.active.size,0);
  assert.equal(q.waiting.length,0);
});

test('changing dates during retry backoff cancels the retry',async t=>{
  const q=new Schedules(day);
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return url==='/api/today'?new Response(null,{status:503}):snapshot(fullCampus(rows),'2027-01-07');
  });
  const original=q.load(day,campusCodes,()=>assert.fail('discarded search rendered'));
  await setImmediate();
  await q.load('2027-01-07',campusCodes,()=>{});
  await original;
  assert.deepEqual(calls,['/api/today','/api/day?date=2027-01-07']);
  assert.equal(q.cache.size,29);
});

import {fetchJSON,Schedules,SEARCH_MS} from './schedules.mjs';

const $ = id => document.getElementById(id);
const selected = new Set();
let rooms=[], run=null, cancelled=false, warmCodes=[];
const pacific = new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Los_Angeles'});
const schedules=new Schedules(pacific.format(new Date()));
$('day').value=$('day').min=schedules.today;
function updateToday(){
  const today=pacific.format(new Date());
  if(today===schedules.today) return false;
  schedules.updateToday(today);
  $('day').min=today;
  // A tab left open overnight must not label yesterday as today.
  if($('day').value && $('day').value<today){
    $('day').value=today;
    return true;
  }
  return false;
}
function time(i){
  const hour=5+Math.floor(i/4);
  return (hour%12||12)+':'+String(i%4*15).padStart(2,'0')+(hour%24<12?' AM':' PM');
}
for(let i=0;i<76;i++){
  $('start').add(new Option(time(i),i));
  $('end').add(new Option(time(i+1),i+1));
}
$('start').value=36;
$('end').value=40;
function sync(){
  const from=+$('start').value;
  for(const option of $('end').options) option.disabled=+option.value<=from;
  if(+$('end').value<=from) $('end').value=Math.min(76,from+4);
}
sync();
function element(tag,text){
  const el=document.createElement(tag);
  el.textContent=text;
  return el;
}
function toggle(name){
  if(selected.has(name)) selected.delete(name); else selected.add(name);
  buildings();
  applyFilters();
}
function buildings(){
  const list=$('buildings');
  const scroll=list.scrollTop;
  list.replaceChildren();
  for(const name of new Set(rooms.map(r=>r.building))){
    const full=name==='TLC'?'Teaching and Learning Complex (TLC)':name;
    if(!full.toLowerCase().includes($('query').value.trim().toLowerCase())) continue;
    const label=element('label',full);
    const box=document.createElement('input');
    box.type='checkbox';
    box.checked=selected.has(name);
    box.onchange=()=>{toggle(name);list.querySelectorAll('input')[box.index]?.focus({preventScroll:true})};
    box.index=list.childElementCount;
    label.prepend(box);
    list.append(label);
  }
  if(!list.childElementCount) list.textContent='No matching buildings';
  list.scrollTop=scroll;
}
function matching(){
  return rooms.filter(r=>(!selected.size||selected.has(r.building))&&r.seats>=+$('min').value&&(!$('seat').value||r.seat===$('seat').value));
}
function applyFilters(){
  // A tab may have been left open past the deadline between filter changes.
  if(run){
    for(const [code,data] of run.data){
      if(!data || schedules.get(run.day,code)) continue;
      run.data.delete(code);
      for(const room of run.rows.keys()) if(room.code===code) run.rows.delete(room);
    }
  }
  render();
}
function roomRow(room,detail){
  const {building,number,seats,seat,url}=room;
  const row=document.createElement('div');
  row.className='row';
  const title=element('b',building+' '+number);
  if(detail) title.append(element('small',detail));
  const link=element('a','Details');
  link.href=url;link.target='_blank';link.rel='noopener';
  link.setAttribute('aria-label','Room details for '+title.firstChild.textContent);
  row.append(title,element('span',seats+' seats'),element('span',seat),link);
  if(room.photos?.length) row.insertBefore(photoToggle(building+' '+number,room.photos,row),link);
  return row;
}
function render(){
  if(!rooms.length) return;
  $('tags').replaceChildren();
  for(const name of selected){
    const tag=element('button',name+' ×');
    tag.onclick=()=>toggle(name);
    $('tags').append(tag);
  }
  const by=$('sort').value;
  const visible=matching();
  if(by!=='name') visible.sort((a,b)=>by==='large'?b.seats-a.seats:a.seats-b.seats);
  const results=$('results');
  const codes=new Map();
  for(const {code} of visible){
    if(code) codes.set(code,(codes.get(code)||0)+1);
  }
  const ordered=[...codes.keys()].sort((a,b)=>codes.get(b)-codes.get(a));
  if(run){
    for(const code of ordered){
      if(run.data.has(code)) continue;
      const data=schedules.get(run.day,code);
      if(data) run.data.set(code,data);
    }
  }
  if(!run) results.replaceChildren();
  $('heading').textContent=run?'Available classrooms':'Classroom directory';
  let count=0,unknown=0;
  const missing=new Set();
  for(const room of visible){
    const {building,code,number}=room;
    let detail='';
    if(run){
      if(code&&!run.data.has(code)) continue;
      const slots=run.data.get(code)?.[number];
      if(typeof slots!=='string'||!/^[01]{76}$/.test(slots)){unknown++;missing.add(building);continue}
      if(slots.slice(run.from,run.to).includes('0'))continue;
      const busy=slots.indexOf('0',run.to);
      detail='Free until '+time(busy<0?76:busy);
    }
    // Keep existing rows (and their open photos) in place as schedules arrive.
    const row=run?.rows.get(room) || roomRow(room,detail);
    if(run) run.rows.set(room,row);
    const current=results.children[count];
    if(row!==current) results.insertBefore(row,current||null);
    count++;
  }
  while(results.children.length>count) results.lastElementChild.remove();
  const pending=run ? ordered.filter(code=>!run.data.has(code)) : [];
  const failed=run ? ordered.filter(code=>run.data.get(code)===null) : [];
  let status=count+' room'+(count===1?'':'s');
  if(!run) status+=' · Check availability to see open time slots.';
  else{
    if(pending.length) status=count ? status+' so far' : 'Looking for rooms…';
    status+=' · '+time(run.from)+' – '+time(run.to);
    if(unknown){
      status+=' · '+unknown+' unverified and excluded';
      if(missing.size<=4) status+=' ('+[...missing].join(', ')+')';
      status+='.';
    }
    if(!pending.length && failed.length && failed.length===codes.size) status='Couldn’t check availability. Please retry the search.';
    else if(!pending.length && failed.length) status+=' Some schedules didn’t load.';
    else if(!count&&!pending.length) status+=' Try a different time or change filters.';
    if(!pending.length && run.day>schedules.today) status+=' · Future schedules may be up to 24 hours old.';
  }
  $('status').textContent=status;
  $('retry').hidden=!!pending.length || !failed.length;
  $('retry').textContent='Retry search';
  $('loading').hidden=!pending.length;
  $('go').disabled=!!pending.length;
  const done=codes.size-pending.length;
  $('go').textContent=pending.length ? 'Checking '+done+'/'+codes.size+'…' : 'Check availability →';
  if(pending.length){
    $('progress').max=codes.size;
    $('progress').value=done;
    $('loading-status').textContent=codes.size===1
      ? 'Checking schedule…' : done+' of '+codes.size+' buildings checked';
  }
  if(run) load(run,pending);
  else{
    warmCodes=ordered;
    preload();
  }
}
function preload(){
  const connection=navigator.connection;
  if(cancelled || document.hidden || navigator.onLine===false || !$('day').validity.valid ||
      connection?.saveData || ['slow-2g','2g'].includes(connection?.effectiveType)){
    schedules.stop();
    return;
  }
  schedules.load($('day').value,warmCodes);
}
function stop(search){
  clearTimeout(search.timer);
  search.timer=null;
  schedules.stop();
}
function load(search,pending){
  if(!pending.length){stop(search);return}
  // Bound the entire queue, including buildings that haven't started yet.
  search.timer ??= setTimeout(()=>{
    if(run!==search) return;
    stop(search);
    for(const {code} of matching()){
      if(code&&!search.data.has(code)) search.data.set(code,null);
    }
    render();
  },SEARCH_MS);
  schedules.load(search.day,pending,(code,data,unavailable=[])=>{
    if(run!==search) return;
    for(const missing of unavailable) search.data.set(missing,null);
    if(code) search.data.set(code,data);
    render();
  });
}
function invalidate(cancel=false){
  if(run) clearTimeout(run.timer);
  cancelled=cancel;
  run=null;sync();render();
}
$('cancel').onclick=()=>invalidate(true);
document.addEventListener('keydown',e=>{
  if(e.key==='Escape' && !$('loading').hidden) invalidate(true);
});
document.addEventListener('visibilitychange',()=>{
  if(!document.hidden && updateToday()) return invalidate();
  if(!document.hidden && run) return applyFilters();
  if(!run) preload();
});
$('search').oninput=()=>{updateToday();invalidate()};
$('search').onsubmit=e=>{
  e.preventDefault();
  if(!rooms.length) return;
  if(updateToday()) return invalidate();
  if(run) clearTimeout(run.timer);
  cancelled=false;
  run={day:$('day').value,from:+$('start').value,to:+$('end').value,
    data:new Map(),rows:new Map(),timer:null};
  render();
};
$('query').oninput=buildings;
for(const id of ['min','seat','sort']) $(id).oninput=applyFilters;
$('clear').onclick=()=>{selected.clear();$('query').value='';buildings();applyFilters()};
$('reset').onclick=()=>{$('min').value=$('seat').value='';$('clear').click()};
async function loadDirectory(){
  $('retry').hidden=true;
  $('status').textContent='Loading rooms…';
  const data=(await fetchJSON('/rooms.json'))?.data;
  if(!Array.isArray(data)||!data.length){
    $('status').textContent='Couldn’t load rooms. Retry or browse classrooms by building.';
    $('retry').textContent='Retry directory';
    $('retry').hidden=false;
    return;
  }
  const building=new URLSearchParams(location.hash.slice(1)).get('building');
  if(data.some(room=>room.building===building)) selected.add(building);
  rooms=data.sort((a,b)=>a.building.localeCompare(b.building)||a.number.localeCompare(b.number,'en',{numeric:true}));
  buildings();render();
}
$('retry').onclick=()=>rooms.length ? $('search').requestSubmit() : loadDirectory();
loadDirectory();

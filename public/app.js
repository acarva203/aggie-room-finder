const $ = id => document.getElementById(id);
const selected = new Set();
let rooms=[], run=null;
const today = new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Los_Angeles'}).format(new Date());
$('day').value=$('day').min=today;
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
  render();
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
function render(){
  $('tags').replaceChildren();
  for(const name of selected){
    const tag=element('button',name+' ×');
    tag.onclick=()=>toggle(name);
    $('tags').append(tag);
  }
  const by=$('sort').value;
  const visible=matching();
  if(by!=='name') visible.sort((a,b)=>by==='large'?b.seats-a.seats:a.seats-b.seats);
  $('results').replaceChildren();
  $('heading').textContent=run?'Available classrooms':'Classroom directory';
  let count=0,pending=0,unknown=0;
  const missing=new Set();
  for(const room of visible){
    const {building,code,number,seats,seat,url}=room;
    let detail='';
    if(run){
      if(code&&!run.data.has(code)){pending++;continue}
      const slots=run.data.get(code)?.[number];
      if(!slots){unknown++;missing.add(building);continue}
      if(slots.slice(run.from,run.to).includes('0'))continue;
      const busy=slots.indexOf('0',run.to);
      detail='Free until '+time(busy<0?76:busy);
    }
    const row=document.createElement('div');
    row.className='row';
    const title=element('b',building+' '+number);
    if(detail) title.append(element('small',detail));
    const link=element('a','Details');
    link.href=url;link.target='_blank';link.rel='noopener';
    link.setAttribute('aria-label','Room details for '+title.firstChild.textContent);
    row.append(title,element('span',seats+' seats'),element('span',seat),link);
    if(room.photos?.length) row.insertBefore(photoToggle(building+" "+number,room.photos,row),link);
    $('results').append(row);
    count++;
  }
  let status=count+' room'+(count===1?'':'s');
  if(!run) status+=' · Check availability to see open time slots.';
  else{
    status+=' · '+time(run.from)+' – '+time(run.to);
    if(pending) status+=' · Checking '+pending+' rooms…';
    if(unknown) status+=' · '+unknown+' unverified and excluded ('+[...missing].join(', ')+').';
    if(!count&&!pending) status+=' Try a different time or change filters.';
  }
  $('status').textContent=status;
  $('go').textContent=pending?'Checking…':'Check availability →';
  $('go').disabled=!!pending;
  const codes=new Set(visible.map(r=>r.code).filter(Boolean));
  updateLoading(codes,pending);
  if(run) load(run,codes);
}
let loadingTimer;
function updateLoading(codes,pending){
  const dialog=$('loading');
  if(!pending){
    clearTimeout(loadingTimer);
    loadingTimer=undefined;
    if(dialog.open) dialog.close();
    return;
  }
  const done=[...codes].filter(code=>run.data.has(code)).length;
  $('progress').max=codes.size;
  if(done) $('progress').value=done;
  else $('progress').removeAttribute('value');
  $('loading-status').textContent=codes.size===1
    ? 'Looking up the building schedule'
    : done+' of '+codes.size+' buildings checked';
  if(loadingTimer===undefined){
    loadingTimer=setTimeout(()=>dialog.showModal(),650);
  }
}
$('cancel').onclick=invalidate;
$('loading').oncancel=e=>{e.preventDefault();invalidate()};
function load(search,codes){
  for(const code of codes){
    if(search.active>=3) break;
    if(search.data.has(code)||search.loading.has(code))continue;
    search.active++;
    search.loading.add(code);
    fetch('/api/schedule?building='+code+'&date='+search.day,{signal:search.controller.signal})
      .then(res=>res.ok?res.json():null).catch(()=>null)
      .then(data=>{
        if(run!==search)return;
        search.active--;
        search.data.set(code,data);
        render();
      });
  }
}
function invalidate(){
  run?.controller.abort();run=null;sync();render();
}
$('search').oninput=invalidate;
$('search').onsubmit=e=>{
  e.preventDefault();
  run?.controller.abort();
  run={day:$('day').value,from:+$('start').value,to:+$('end').value,data:new Map(),loading:new Set(),active:0,controller:new AbortController()};
  render();
};
$('query').oninput=buildings;
for(const id of ['min','seat','sort']) $(id).oninput=render;
$('clear').onclick=()=>{selected.clear();$('query').value='';buildings();render()};
$('reset').onclick=()=>{$('min').value=$('seat').value='';$('clear').click()};
fetch('rooms.json').then(r=>r.json()).then(data=>{
  const building=new URLSearchParams(location.hash.slice(1)).get('building');
  if(data.some(room=>room.building===building)) selected.add(building);
  rooms=data.sort((a,b)=>a.building.localeCompare(b.building)||a.number.localeCompare(b.number,'en',{numeric:true}));
  buildings();render();
})
.catch(()=>{$('status').textContent='Could not load the classroom directory. Reload to retry.'});

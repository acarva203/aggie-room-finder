const MAX_REQUESTS=5, REQUEST_MS=6000, MAX_ENTRIES=90;
export const SEARCH_MS=15000;

export async function fetchJSON(url, controller=new AbortController(), priority='auto'){
  const timer=setTimeout(()=>controller.abort(),REQUEST_MS);
  try{
    const response=await fetch(url,{signal:controller.signal,priority});
    if(response.ok) return {data:await response.json(),headers:response.headers};
  }catch{
    // A timeout, cancellation or unreadable response is never availability.
  }finally{
    clearTimeout(timer);
  }
  return null;
}

// A day covers every start/end time. Keep the origin's expiry across cache hits.
function expiry(headers){
  const now=Date.now();
  const deadline=Number(headers.get('X-Schedule-Expires'))*1000;
  const serverTime=Date.parse(headers.get('Date')) || 0;
  const age=Number(headers.get('Age'))*1000;
  return now+Math.min(300000,deadline-Math.max(now,serverTime+age));
}

export class Schedules {
  cache=new Map();
  active=new Map();
  waiting=[];

  get(day,code){
    const key=day+'/'+code;
    const entry=this.cache.get(key);
    if(entry && entry.expires>Date.now()) return entry.data;
    this.cache.delete(key);
  }

  stop(){
    this.load(null,[]);
  }

  // A submit adopts matching preloads, including unfinished requests. Only
  // the latest search receives results, even if an aborted fetch finishes.
  load(day,codes,onResult=null){
    clearTimeout(this.delay);
    clearTimeout(this.deadline);
    for(const [code,controller] of this.active){
      if(day!==this.day || !codes.includes(code)){
        this.active.delete(code);
        controller.abort();
      }
    }
    this.day=day;
    this.onResult=onResult;
    this.waiting=codes.filter(code=>!this.active.has(code) && !this.get(day,code));
    if(onResult) return this.pump();
    if(!this.active.size && !this.waiting.length) return;
    const start=()=>{
      this.deadline=setTimeout(()=>this.stop(),SEARCH_MS);
      this.pump();
    };
    // Let date/filter edits settle without pausing work already in progress.
    if(this.active.size) start();
    else this.delay=setTimeout(start,300);
  }

  pump(){
    while(this.active.size<MAX_REQUESTS && this.waiting.length){
      const code=this.waiting.shift();
      const controller=new AbortController();
      this.active.set(code,controller);
      this.request(this.day,code,controller);
    }
    if(!this.active.size) clearTimeout(this.deadline);
  }

  async request(day,code,controller){
    const params=new URLSearchParams({building:code,date:day});
    const result=await fetchJSON('/api/schedule?'+params,controller,this.onResult?'auto':'low');
    if(this.active.get(code)!==controller) return;
    this.active.delete(code);
    const data=result?.data;
    const valid=data && typeof data==='object' && !Array.isArray(data) &&
      Object.values(data).some(slots=>typeof slots==='string' && /^[01]{76}$/.test(slots));
    if(valid){
      const expires=expiry(result.headers);
      if(expires>Date.now()){
        this.cache.set(day+'/'+code,{data,expires});
        if(this.cache.size>MAX_ENTRIES) this.cache.delete(this.cache.keys().next().value);
      }
    }
    if(this.onResult) this.onResult(code,valid?data:null);
    this.pump();
  }
}

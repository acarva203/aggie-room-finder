const MAX_REQUESTS=5, REQUEST_MS=6000, MAX_ENTRIES=256;
const DAY_MS=24*60*60*1000, TODAY_MS=5*60*1000, WEEK_MS=7*DAY_MS;
export const SEARCH_MS=15000;

export async function fetchJSON(url, controller=new AbortController(), priority='auto', timeout=REQUEST_MS, cache='default'){
  const timer=setTimeout(()=>controller.abort(),timeout);
  try{
    const response=await fetch(url,{signal:controller.signal,priority,cache});
    if(response.ok) return {data:await response.json(),headers:response.headers};
  }catch{
    // A timeout, cancellation or unreadable response is never availability.
  }finally{
    clearTimeout(timer);
  }
  return null;
}

// A day covers every start/end time. Keep the origin's expiry across cache hits.
function expiry(headers,day,today){
  const now=Date.now();
  const deadline=Number(headers.get('X-Schedule-Expires'))*1000;
  const serverTime=Date.parse(headers.get('Date')) || 0;
  const age=Number(headers.get('Age'))*1000;
  const lifetime=today && day>today ? DAY_MS : TODAY_MS;
  return now+Math.min(lifetime,deadline-Math.max(now,serverTime+age));
}

function validSchedule(data){
  return data && typeof data==='object' && !Array.isArray(data) &&
    Object.values(data).some(slots=>typeof slots==='string' && /^[01]{76}$/.test(slots));
}

export class Schedules {
  cache=new Map();
  active=new Map();
  waiting=[];
  nextBundle=new Map();

  constructor(today){
    this.today=today;
  }

  updateToday(today){
    if(this.today===today) return;
    this.today=today;
    this.nextBundle.clear();
    // Drop the previous forecast when the date becomes today, even after tab sleep.
    for(const key of this.cache.keys()){
      if(key.split('/')[0]<=today) this.cache.delete(key);
    }
  }

  bundleURL(day){
    if(!day || !this.today) return null;
    if(day===this.today) return '/api/today';
    // ISO date-only values are interpreted at UTC midnight, including DST weeks.
    const ahead=Date.parse(day)-Date.parse(this.today);
    if(ahead>0 && ahead<=WEEK_MS && this.waiting.length>MAX_REQUESTS){
      return '/api/day?date='+encodeURIComponent(day);
    }
    return null;
  }

  remember(day,code,data,expires){
    this.cache.set(day+'/'+code,{data,expires});
    if(this.cache.size>MAX_ENTRIES) this.cache.delete(this.cache.keys().next().value);
  }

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
    if(this.bundle && (this.day!==day || !codes.length)){
      this.bundle.abort();
      this.bundle=null;
    }
    for(const [code,controller] of this.active){
      if(day!==this.day || !codes.includes(code)){
        this.active.delete(code);
        controller.abort();
      }
    }
    this.day=day;
    this.onResult=onResult;
    this.waiting=codes.filter(code=>!this.active.has(code) && !this.get(day,code));
    if(this.bundle) return;
    if(!this.active.size && !this.waiting.length) return;
    const start=()=>{
      if(!onResult) this.deadline=setTimeout(()=>this.stop(),SEARCH_MS);
      const url=this.bundleURL(day);
      if(url && !this.active.size && Date.now()>=(this.nextBundle.get(day)||0)){
        this.bundle=new AbortController();
        return this.requestDay(day,url,this.bundle);
      }
      this.pump();
    };
    // Start today and explicit searches immediately. Let future date edits settle.
    if(onResult || day===this.today || this.active.size) return start();
    this.delay=setTimeout(start,300);
  }

  async requestDay(day,url,controller){
    const result=await fetchJSON(url,controller,'auto',4000);
    if(this.bundle!==controller) return;
    this.bundle=null;
    const body=result?.data;
    const now=Date.now();
    const expires=result && Math.min(expiry(result.headers,day,this.today),Number(body?.expires)*1000);
    // A failed or expired snapshot falls back to individual building requests.
    this.nextBundle.set(day,now+30000);
    if(body?.date===day && expires>now && body.buildings && typeof body.buildings==='object'){
      for(const [code,rows] of Object.entries(body.buildings)){
        if(validSchedule(rows)) this.remember(day,code,rows,expires);
      }
      this.nextBundle.set(day,expires);
    }
    this.waiting=this.waiting.filter(code=>!this.get(day,code));
    // Render all cached rows together. The caller recomputes any missing codes.
    if(this.onResult) this.onResult();
    this.pump();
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
    const url='/api/schedule?'+params;
    const priority=this.onResult?'auto':'low';
    let result=await fetchJSON(url,controller,priority);
    if(this.active.get(code)!==controller) return;
    // A response can cross its deadline in flight. Retry once, then exclude it.
    if(result && !(expiry(result.headers,day,this.today)>Date.now())){
      result=await fetchJSON(url,controller,priority,REQUEST_MS,'reload');
    }
    if(this.active.get(code)!==controller) return;
    this.active.delete(code);
    const data=result?.data;
    const expires=result && expiry(result.headers,day,this.today);
    const valid=validSchedule(data) && expires>Date.now();
    if(valid) this.remember(day,code,data,expires);
    if(this.onResult) this.onResult(code,valid?data:null);
    this.pump();
  }
}

import gzip, json, re, urllib.request, time, threading, os, zlib
from datetime import date, datetime, timedelta
from html import unescape
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs
from zoneinfo import ZoneInfo

PUBLIC = Path(__file__).resolve().parent / 'public'
CODES = {r['code'] for r in json.loads((PUBLIC/'rooms.json').read_text()) if r['code']}
CES = 'https://ces-apps.ucdavis.edu/Public/plan/space/spaceAvail2.cfm'
cache = {}
locks = {code: threading.Lock() for code in CODES}
limit = threading.Semaphore(5)
PACIFIC = ZoneInfo('America/Los_Angeles')
TODAY_SECONDS = 5 * 60
FUTURE_SECONDS = 24 * 60 * 60
CES_HEADERS = {
    "User-Agent":"OpenSeat/1.0 (UC Davis classroom directory)",
    "Accept-Encoding":"gzip",
}

def ces_fields(code, day):
    return dict(bldgid=code,roomid='',date=day.strftime('%Y%m%d'),getDate=day.strftime('%m/%d/%Y'))

def schedule_deadline(day, now):
    """Never reuse a forecast once its date becomes today in Davis."""
    today = datetime.fromtimestamp(now, PACIFIC).date()
    if day > today:
        lifetime, cutoff = FUTURE_SECONDS, day
    else:
        lifetime, cutoff = TODAY_SECONDS, today + timedelta(days=1)
    midnight = datetime.combine(cutoff, datetime.min.time(), PACIFIC)
    return min(int(now) + lifetime, int(midnight.timestamp()))

def parse(html, day):
    stamp = f"{day:%B} {day.day}, {day.year}"
    if stamp not in html or '5<br>&nbsp;am' not in html:
        raise ValueError('Unexpected schedule')
    blocked = set(re.findall(r'class="[^"]*shremBlock[^"]*" data-index="(\d+)"',html))
    rows = {}
    for row in html.split('<tr class="dataRows">')[1:]:
        link = re.search(r'<a [^>]*>([^<]+)</a>', row)
        cells = re.findall(r'<td class="([^"]+)" data-index="(\d+)"',row)
        if not link or [int(i) for _,i in cells] != list(range(1,77)):
            continue
        label = unescape(link[1]).strip().upper().removesuffix(' HALL')
        nums = re.findall(r'(?<!\d)\d+[A-Z]?(?!\d)',label)
        if not nums and label in ('ROCK','CALIFORNIA'):
            nums = ['194' if label=='ROCK' else '1100']
        if len(nums)!=1: continue
        key = nums[0].lstrip('0')
        slots = ''.join('1' if color=='space-white' and i not in blocked else '0' for color,i in cells)
        rows[key] = slots if key not in rows else None
    if not rows: raise ValueError('No readable room rows')
    return rows

def schedule(code,day):
    """Return a full day's slots and their original absolute expiry."""
    with locks[code]:
        now = time.time()
        expires = schedule_deadline(day, now)
        old = cache.get(code, {}).get(day)
        if old and now < old[1] <= expires:
            return old
        body=urlencode(ces_fields(code,day))
        with limit:
            req=urllib.request.Request(CES,body.encode(),headers=CES_HEADERS)
            with urllib.request.urlopen(req,timeout=5) as response:
                raw=response.read()
                if response.headers.get('Content-Encoding', '').lower() == 'gzip':
                    try:
                        raw = gzip.decompress(raw)
                    except (OSError, EOFError, zlib.error) as exc:
                        raise ValueError('Invalid compressed schedule') from exc
        rows=parse(raw.decode(errors='replace'),day)
        if expires <= time.time():
            raise ValueError('Schedule expired during lookup')
        # Keep a bounded set per building so checking tomorrow cannot evict today.
        days = cache.setdefault(code, {})
        days.pop(day, None)
        days[day] = (rows, expires)
        if len(days) > 8:
            del days[next(iter(days))]
        return rows, expires

def schedule_response(code, day):
    from campus import DAYS_AHEAD, cached_day, pacific_date
    today = pacific_date()
    cached = cached_day(day) if today <= day <= today + timedelta(days=DAYS_AHEAD) else None
    if cached and code in cached['buildings']:
        rows, expires = cached['buildings'][code], cached['expires']
    else:
        rows, expires = schedule(code, day)
    remaining = max(0, int(expires - time.time()))
    # Reserve up to a minute for repeat lookups in the browser, even if the
    # edge cache serves its last fresh copy just before it expires.
    browser = min(60, remaining)
    policy = f'public, max-age={browser}, s-maxage={remaining - browser}, must-revalidate'
    # Keep the original deadline when a browser or CDN replays this response.
    return json.dumps(rows).encode(), policy, expires

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(PUBLIC),**kwargs)

    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=="/api/today":
            from campus import serve_today
            return serve_today(self)
        if url.path=="/api/day":
            from campus import serve_day
            return serve_day(self)
        if url.path!="/api/schedule": return super().do_GET()
        args=parse_qs(url.query)
        try:
            code=args['building'][0]
            day=date.fromisoformat(args['date'][0])
            if code not in CODES: raise ValueError()
        except (KeyError,ValueError):
            return self.send_error(400)
        try:
            data, policy, expires = schedule_response(code, day)
        except (ValueError,OSError):
            return self.send_error(502)
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control',policy)
        self.send_header('X-Schedule-Expires',str(expires))
        self.end_headers()
        self.wfile.write(data)

if __name__=='__main__':
    ThreadingHTTPServer(('127.0.0.1',int(os.getenv('PORT','8000'))),Handler).serve_forever()

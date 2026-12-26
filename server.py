import json, re, urllib.request, time, threading, os
from datetime import date
from html import unescape
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs

PUBLIC = Path(__file__).resolve().parent / 'public'
CODES = {r['code'] for r in json.loads((PUBLIC/'rooms.json').read_text()) if r['code']}
CES = 'https://ces-apps.ucdavis.edu/Public/plan/space/spaceAvail2.cfm'
cache = {}
locks = {code: threading.Lock() for code in CODES}
limit = threading.Semaphore(3)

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
    with locks[code]:
        old = cache.get(code)
        if old and old[0]==day and time.monotonic()-old[1]<300:
            return old[2]
        body=urlencode(dict(bldgid=code,roomid='',date=day.strftime('%Y%m%d'),getDate=day.strftime('%m/%d/%Y')))
        with limit:
            req=urllib.request.Request(CES,body.encode(),headers={"User-Agent":"OpenSeat/1.0 (UC Davis classroom directory)"})
            with urllib.request.urlopen(req,timeout=18) as response:
                raw=response.read()
        rows=parse(raw.decode(errors='replace'),day)
        cache[code]=(day,time.monotonic(),rows)
        return rows

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(PUBLIC),**kwargs)

    def do_GET(self):
        url=urlsplit(self.path)
        if url.path!="/api/schedule": return super().do_GET()
        args=parse_qs(url.query)
        try:
            code=args['building'][0]
            day=date.fromisoformat(args['date'][0])
            if code not in CODES: raise ValueError()
        except (KeyError,ValueError):
            return self.send_error(400)
        try:
            data=json.dumps(schedule(code,day)).encode()
        except (ValueError,OSError):
            return self.send_error(502)
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)

if __name__=='__main__':
    ThreadingHTTPServer(('127.0.0.1',int(os.getenv('PORT','8000'))),Handler).serve_forever()

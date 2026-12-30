"""One snapshot of today's UC Davis schedules for all visitors."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx2
from vercel.cache import get_cache

from server import CES, CES_HEADERS, CODES, FRESH_SECONDS, ces_fields, limit, parse

PACIFIC = ZoneInfo('America/Los_Angeles')
shared = get_cache(namespace='aggie-room-finder-v1')
refresh_lock = threading.Lock()
REFRESH_EARLY = 60


def fetch_campus(day):
    # Reuse connections. A missing building can still be checked separately.
    cutoff = time.monotonic() + 2.5
    with httpx2.Client(headers=CES_HEADERS, timeout=2.5) as client:
        def fetch_building(code):
            with limit:
                remaining = cutoff - time.monotonic()
                if remaining <= 0:
                    return code, None
                try:
                    result = client.post(CES, data=ces_fields(code, day), timeout=remaining)
                    result.raise_for_status()
                    return code, parse(result.content.decode(errors='replace'), day)
                except (httpx2.HTTPError, ValueError, OSError):
                    return code, None

        with ThreadPoolExecutor(max_workers=5) as pool:
            return {k: v for k, v in pool.map(fetch_building, sorted(CODES)) if v}


def snapshot():
    # A scheduled GET and a visitor arriving together share one refresh.
    with refresh_lock:
        now = int(time.time())
        local = datetime.fromtimestamp(now, PACIFIC)
        day = local.date()
        key = day.isoformat()
        cached = shared.get(key)
        if cached and cached['date'] == key and cached['expires'] > now + REFRESH_EARLY:
            return cached

        # Age from the start of the fetch. Neither a deployment nor a cache
        # hit resets this deadline. Pacific midnight ends the snapshot early.
        midnight = datetime.combine(day + timedelta(days=1), datetime.min.time(), PACIFIC)
        expires = min(now + FRESH_SECONDS, int(midnight.timestamp()))
        buildings = fetch_campus(day)
        data = {'date':key, 'expires':expires, 'buildings':buildings}
        remaining = expires - int(time.time())
        if remaining <= 0:
            return None
        if buildings.keys() == CODES:
            shared.set(key, data, {'ttl':remaining})
        elif cached and cached['date'] == key and cached['expires'] > time.time():
            return cached
        return data


def serve_today(handler):
    data = snapshot()
    if not data or not data['buildings']:
        return handler.send_error(503)
    body = json.dumps(data, separators=(',', ':')).encode()
    remaining = data['expires'] - int(time.time())
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('X-Schedule-Expires', str(data['expires']))
    if data['buildings'].keys() == CODES and remaining > REFRESH_EARLY:
        # Revalidate on traffic in the last minute, always within five minutes.
        handler.send_header('Cache-Control', 'public, max-age=0, must-revalidate')
        handler.send_header('Vercel-CDN-Cache-Control',
                            f'public, s-maxage={remaining-REFRESH_EARLY}, '
                            f'stale-while-revalidate={REFRESH_EARLY-5}')
    else:
        handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body)

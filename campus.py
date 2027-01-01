"""Fresh, date-specific UC Davis schedules shared by visitors and morning jobs."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx2
from vercel.cache import get_cache

from refresh import RETRY_SECONDS, coordinate
from server import CES, CES_HEADERS, CODES, PACIFIC, ces_fields, limit, parse, schedule_deadline

shared = get_cache(namespace='aggie-room-finder-v1')
recovery = get_cache(namespace='aggie-room-finder-recovery')
REFRESH_EARLY = 60
DAYS_AHEAD = 7
# Dates in the rolling window have distinct slots. Group local callers
# before sending requests to the cross-process coordinator.
refresh_locks = [threading.Lock() for _ in range(DAYS_AHEAD + 1)]


def fetch_campus(day, codes=None, *, budget=2.5):
    # Reuse connections. A missing building can still be checked separately.
    cutoff = time.monotonic() + budget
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
            requested = CODES if codes is None else codes
            return {k: v for k, v in pool.map(fetch_building, sorted(requested)) if v}


def pacific_date():
    return datetime.fromtimestamp(time.time(), PACIFIC).date()


def cached_day(day):
    """Read a complete day without triggering a refresh for a small search."""
    key = day.isoformat()
    cached = shared.get(key)
    now = time.time()
    if (cached and cached['date'] == key and cached['buildings'].keys() == CODES
            and now < cached['expires'] <= schedule_deadline(day, now)):
        return cached
    return None


def snapshot(day=None, *, preparing=False):
    today = pacific_date()
    day = day or today
    if not today <= day <= today + timedelta(days=DAYS_AHEAD):
        raise ValueError("Date outside the rolling schedule window")
    key = day.isoformat()

    def reusable(cached, now):
        # A morning job replaces last night's copy. Coalesce repeated
        # preparations and avoid refreshing in a loop just before midnight.
        morning = preparing and day > today
        return cached and cached['expires'] > now and (
            now - cached.get('checked', 0) < 60 or
            (not morning and cached['expires'] > now + REFRESH_EARLY))

    # Fresh reads can overlap, including while a morning job is running.
    cached = cached_day(day)
    if reusable(cached, time.time()):
        return cached

    def read():
        # Recheck inside the date lock. Another caller may have refreshed
        # the schedule between the first read and acquiring the lock.
        cached = cached_day(day)
        now = time.time()
        if reusable(cached, now):
            return cached, False
        # Briefly share confirmed rows while retries cool down. Incomplete
        # data never replaces a full schedule or enters the CDN.
        recent = recovery.get(key)
        if recent and recent['date'] == key and recent['expires'] > now:
            return cached or recent, False
        return cached, True

    def rebuild(cached, owns_lease=lambda: True):
        now = int(time.time())
        if pacific_date() != today:
            return None
        expires = schedule_deadline(day, now)
        buildings = fetch_campus(day)
        if buildings and buildings.keys() != CODES and owns_lease():
            missing = CODES - buildings.keys()
            # Repair just the gaps once on the server, on behalf of all tabs.
            if preparing:
                buildings.update(fetch_campus(day, missing))
            else:
                buildings.update(fetch_campus(day, missing, budget=1))
        data = {'date':key, 'expires':expires, 'buildings':buildings, 'checked':now}
        remaining = expires - int(time.time())
        if remaining <= 0:
            return None
        if not owns_lease():
            return cached_day(day)
        if buildings.keys() == CODES:
            data['complete'] = True
            shared.set(key, data, {'ttl':remaining})
        else:
            recovery.set(key, data, {'ttl':min(remaining, RETRY_SECONDS)})
            if cached and cached['expires'] > time.time():
                return cached
        return data

    with refresh_locks[day.toordinal() % len(refresh_locks)]:
        return coordinate(day, today, read, rebuild, preparing=preparing)


def prepare_week():
    # Keep the same five-connection limit as one campus search. Process one
    # date at a time and still try later dates if a lookup is incomplete.
    today = pacific_date()
    incomplete = []
    for offset in range(1, DAYS_AHEAD + 1):
        day = today + timedelta(days=offset)
        data = snapshot(day, preparing=True)
        count = len(data['buildings']) if data else 0
        print(f'{day} {count}/{len(CODES)} buildings', flush=True)
        if count != len(CODES):
            incomplete.append(day.isoformat())
    if incomplete:
        raise RuntimeError('Incomplete schedules for ' + ', '.join(incomplete))


def serve_day(handler):
    args = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
    try:
        raw, = args.get('date', [])
        day = date.fromisoformat(raw)
        if raw != day.isoformat():
            raise ValueError()
        data = snapshot(day)
    except ValueError:
        return handler.send_error(400)
    serve_snapshot(handler, data)


def serve_today(handler):
    # Scheduled checks can allow more time to repair missing buildings.
    preparing = handler.headers.get('X-Prepare-Schedules') == '1'
    serve_snapshot(handler, snapshot(preparing=preparing))


def serve_snapshot(handler, data):
    if not data or not data['buildings']:
        return handler.send_error(503)
    body = json.dumps(data, separators=(',', ':')).encode()
    remaining = data['expires'] - int(time.time())
    if remaining <= 0:
        return handler.send_error(503)
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('X-Schedule-Expires', str(data['expires']))
    if data['buildings'].keys() == CODES and remaining > REFRESH_EARLY:
        # Revalidate the edge against shared storage so a morning refresh
        # reaches new visitors without another round of campus lookups.
        edge = min(remaining - REFRESH_EARLY, 240)
        handler.send_header('Cache-Control', 'public, max-age=0, must-revalidate')
        handler.send_header('Vercel-CDN-Cache-Control',
                            f'public, s-maxage={edge}, '
                            f'stale-while-revalidate={REFRESH_EARLY-5}')
    else:
        handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body)

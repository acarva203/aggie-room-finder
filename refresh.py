"""Coordinate one campus refresh per Pacific date using Vercel Queues."""
import os
import random
import time

from vercel.cache import get_cache
from vercel.queue import ALL_DEPLOYMENTS, DuplicateIdempotencyKeyError, QueueError
from vercel.queue.sync import QueueClient


LEASE_SECONDS = 15
RETRY_SECONDS = 3
# Only the last completed refresh time lives here. It must outlive the
# snapshot so an expired day can start a new publish without a clock race.
generations = get_cache(namespace='aggie-room-finder-refresh')


def _report(error):
    print(f'Schedule coordination unavailable ({type(error).__name__})', flush=True)


def coordinate(day, today, read, rebuild, *, preparing=False):
    """Read returns (usable result, still needs refresh). Only a lease holder rebuilds."""
    cached, needed = read()
    if not needed:
        return cached
    # Local development has one in-memory cache and one Python process.
    if not (os.getenv('VERCEL') or os.getenv('VERCEL_QUEUE_BASE_URL')):
        return rebuild(cached)

    # Each date has its own topic so a consumer can never claim a different
    # date's work. A forecast's idempotency window must not cross midnight.
    phase = 'today' if day == today else 'future'
    topic = f'room-refresh-{phase}-{day.isoformat()}'
    generation = generations.get(topic) or 'initial'
    key = f'{topic}-{generation}'
    queue = QueueClient(region='sfo1', deployment=ALL_DEPLOYMENTS, timeout=1.5)
    deadline = time.monotonic() + (5.5 if preparing else 3.5)
    try:
        try:
            sent = queue.send(topic, {'date': day.isoformat()}, idempotency_key=key, retention=60)
            state = 'published' if sent else 'deferred'
        except DuplicateIdempotencyKeyError:
            state = 'duplicate'
        # Sending a message does not grant ownership. Only one competing
        # consumer can receive the deduplicated request during its lease.
        attempt = 0
        while time.monotonic() < deadline:
            if attempt == 1 or attempt % 3 == 0:
                start = time.monotonic()
                for delivery in queue.poll(topic, 'refresh', limit=1, lease_duration=LEASE_SECONDS):
                    message = delivery.accept()
                    return _run_owner(queue, topic, message, start, read, rebuild)
            cached, needed = read()
            if not needed or (cached and not preparing):
                return cached
            time.sleep(min(.08 * 1.6 ** attempt, .45) * random.uniform(.8, 1.2))
            attempt += 1
        print(f'No refresh delivery for {day} (publish {state}, generation {generation})', flush=True)
    except (QueueError, OSError) as error:
        _report(error)
    # A coordinator failure must not turn every waiting server into a writer.
    return read()[0]


def _run_owner(queue, topic, message, start, read, rebuild):
    def owns_lease():
        limits = (message.metadata.expires_at, message.metadata.visibility_deadline)
        return (time.monotonic() - start < LEASE_SECONDS - 2
                and all(not limit or time.time() < limit.timestamp() - 2 for limit in limits))

    done = False
    try:
        # Someone may have finished between our first cache read and polling.
        cached, needed = read()
        if not needed:
            return cached
        if not owns_lease():
            return cached
        result = rebuild(cached, owns_lease)
        done = bool(result and result is not cached and result.get('complete'))
        if done:
            # Acknowledge only this delivery. The next scheduled refresh is a
            # distinct operation, even when it is for the same Pacific date.
            generations.set(topic, result['checked'], {'ttl': 8 * 86400})
        return result
    finally:
        try:
            if done:
                queue.acknowledge(message)
            else:
                queue.retry_after(message, RETRY_SECONDS)
        except (QueueError, OSError) as error:
            # The receipt is specific to this delivery. Never release a
            # replacement worker's lease, even after a slow upstream call.
            _report(error)

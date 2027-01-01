"""Coordination tests use the same worker callback as the public and scheduled routes."""
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

from vercel.queue import QueueError

import campus
import refresh
import server


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2027, 1, 6)
        now = datetime(2027, 1, 6, 12, tzinfo=server.PACIFIC)
        self.clock = self.enterContext(patch('campus.time.time', return_value=now.timestamp()))
        self.enterContext(patch.dict(os.environ, {'VERCEL':'1'}))
        self.enterContext(patch('campus.CODES', {'A','B'}))
        self.rows = {'1060':'1'*76}
        self.full = {'A':self.rows, 'B':self.rows}
        self.old = dict(date=str(self.day), expires=int(now.timestamp())+20, buildings=self.full)
        self.fresh = dict(self.old, expires=int(now.timestamp())+300)
        self.shared = self.enterContext(patch('campus.shared'))
        self.shared.get.return_value = None
        self.recovery = self.enterContext(patch('campus.recovery'))
        self.recovery.get.return_value = None
        self.generations = self.enterContext(patch('refresh.generations'))
        self.generations.get.return_value = None
        self.client = self.enterContext(patch('refresh.QueueClient'))
        self.queue = self.client.return_value
        self.delivery = Mock()
        self.message = self.delivery.accept.return_value
        self.message.metadata.expires_at = now + timedelta(seconds=60)
        self.message.metadata.visibility_deadline = now + timedelta(seconds=15)
        self.queue.poll.return_value = [self.delivery]
        self.fetch = self.enterContext(patch('campus.fetch_campus',return_value=self.full))

    def test_warm_campus_and_single_building_use_same_deadline(self):
        self.shared.get.return_value = self.fresh
        self.assertEqual(campus.snapshot(), self.fresh)
        with patch('server.schedule') as individual:
            rows, _, expires = server.schedule_response('A', self.day)
            self.assertEqual(json.loads(rows), self.rows)
            self.assertEqual(expires, self.fresh['expires'])
            individual.assert_not_called()
        self.fetch.assert_not_called()
        self.client.assert_not_called()
        self.generations.get.assert_not_called()

    def test_same_day_hits_read_concurrently_without_coordination(self):
        # Neither read can finish until the other one has started.
        barrier = threading.Barrier(2, timeout=3)

        def load(key):
            barrier.wait()
            return self.fresh

        self.shared.get.side_effect = load
        with ThreadPoolExecutor(max_workers=2) as pool:
            today = pool.submit(campus.snapshot)
            dated = pool.submit(campus.snapshot, self.day)
            self.assertEqual(today.result(), self.fresh)
            self.assertEqual(dated.result(), self.fresh)
        self.assertEqual(self.shared.get.call_count, 2)
        self.recovery.get.assert_not_called()
        self.client.assert_not_called()
        self.fetch.assert_not_called()

    def test_future_search_can_read_during_morning_refresh(self):
        tomorrow = self.day + timedelta(days=1)
        cached = dict(self.fresh, date=str(tomorrow), checked=self.clock.return_value-3600)
        self.shared.get.return_value = cached
        started, finish = threading.Event(), threading.Event()

        def rebuild(day):
            started.set()
            self.assertTrue(finish.wait(5))
            return self.full

        self.fetch.side_effect = rebuild
        with ThreadPoolExecutor(max_workers=2) as pool:
            job = pool.submit(campus.snapshot, tomorrow, preparing=True)
            try:
                self.assertTrue(started.wait(3))
                search = pool.submit(campus.snapshot, tomorrow)
                self.assertEqual(search.result(timeout=2), cached)
            finally:
                finish.set()
            self.assertGreater(job.result()['expires'], cached['expires'])
        self.fetch.assert_called_once_with(tomorrow)

    def test_miss_rechecks_under_lock_before_contacting_queue(self):
        self.shared.get.side_effect = [None, self.fresh]
        self.assertEqual(campus.snapshot(), self.fresh)
        self.client.assert_not_called()
        self.fetch.assert_not_called()

    def test_simultaneous_misses_share_one_rebuild(self):
        # Both readers observe the miss before either can try to refresh.
        barrier = threading.Barrier(2, timeout=3)
        store, local = {}, threading.local()

        def load(key):
            result = store.get(key)
            if not getattr(local, 'started', False):
                local.started = True
                barrier.wait()
            return result

        self.shared.get.side_effect = load
        self.shared.set.side_effect = lambda key, data, options: store.update({key:data})
        with ThreadPoolExecutor(max_workers=2) as pool:
            job = pool.submit(campus.snapshot, preparing=True)
            search = pool.submit(campus.snapshot)
            self.assertEqual(job.result(), search.result())
        self.assertEqual(store[str(self.day)]['buildings'], self.full)
        self.queue.send.assert_called_once()
        self.fetch.assert_called_once_with(self.day)

    def test_expired_snapshot_never_used_for_building(self):
        self.shared.get.return_value = self.old
        self.clock.return_value = self.old['expires']
        with patch('server.schedule',return_value=(self.rows,self.fresh['expires'])) as individual:
            server.schedule_response('A', self.day)
            individual.assert_called_once_with('A',self.day)

    def test_lease_holder_repairs_only_gaps_then_acknowledges(self):
        self.fetch.side_effect = [{'A':self.rows}, {'B':self.rows}]
        self.assertEqual(campus.snapshot()['buildings'], self.full)
        self.fetch.assert_called_with(self.day, {'B'}, budget=1)
        topic = self.queue.send.call_args.args[0]
        self.assertEqual(topic+'-initial', self.queue.send.call_args.kwargs['idempotency_key'])
        self.queue.poll.assert_called_once_with(topic,'refresh',limit=1,lease_duration=15)
        self.shared.set.assert_called_once()
        self.queue.acknowledge.assert_called_once_with(self.message)

    def test_next_refresh_after_expiry_gets_distinct_publish_key(self):
        versions = {}
        self.generations.get.side_effect = versions.get
        self.generations.set.side_effect = lambda key, value, options: versions.update({key:value})
        first = campus.snapshot(preparing=True)
        # The schedule itself has expired and been evicted from shared storage.
        self.clock.return_value = first['expires'] + 1
        self.message.metadata.expires_at += timedelta(seconds=301)
        self.message.metadata.visibility_deadline += timedelta(seconds=301)
        second = campus.snapshot()
        a, b = self.queue.send.call_args_list
        self.assertEqual(a.args[0], b.args[0])
        self.assertNotEqual(a.kwargs['idempotency_key'], b.kwargs['idempotency_key'])
        self.assertEqual(second['checked'], first['checked'] + 301)
        self.assertEqual(self.queue.acknowledge.call_count, 2)

    def test_scheduled_and_interactive_retries_use_one_key_across_minute(self):
        self.generations.get.return_value = 1234
        self.queue.send.side_effect = QueueError('offline')
        self.clock.return_value -= 1
        campus.snapshot(preparing=True)
        self.clock.return_value += 2
        campus.snapshot()
        a, b = self.queue.send.call_args_list
        self.assertEqual(a.kwargs['idempotency_key'], b.kwargs['idempotency_key'])
        self.generations.set.assert_not_called()
        self.fetch.assert_not_called()

    def test_late_delivery_during_scheduled_wait_still_gets_polled(self):
        self.queue.poll.side_effect = [[], [], [], [], [self.delivery]]
        with patch('refresh.time.sleep'):
            self.assertTrue(campus.snapshot(preparing=True)['complete'])
        self.fetch.assert_called_once()

    def test_follower_reuses_unexpired_copy_while_owner_is_busy(self):
        self.shared.get.return_value = self.old
        self.queue.poll.return_value = []
        self.assertEqual(campus.snapshot(), self.old)
        self.fetch.assert_not_called()

    def test_cold_follower_reads_published_snapshot_without_rebuilding(self):
        self.shared.get.side_effect = [None, None, None, self.fresh]
        self.queue.poll.return_value = []
        with patch('refresh.time.sleep'):
            self.assertEqual(campus.snapshot(), self.fresh)
        self.fetch.assert_not_called()
        self.queue.acknowledge.assert_not_called()

    def test_winner_rechecks_before_fetch(self):
        self.shared.get.side_effect = [None, None, self.fresh]
        self.assertEqual(campus.snapshot(), self.fresh)
        self.queue.poll.assert_called_once()
        self.fetch.assert_not_called()

    def test_no_uncoordinated_fetch_on_queue_outage(self):
        self.queue.send.side_effect = QueueError('down')
        self.assertIsNone(campus.snapshot())
        self.fetch.assert_not_called()

    def test_crashed_refresh_leaves_work_retryable(self):
        self.fetch.side_effect = RuntimeError('interrupted')
        with self.assertRaises(RuntimeError):
            campus.snapshot()
        self.queue.retry_after.assert_called_once_with(self.message, refresh.RETRY_SECONDS)
        self.generations.set.assert_not_called()
        self.queue.acknowledge.assert_not_called()
        self.shared.set.assert_not_called()

    def test_delayed_owner_cannot_publish_after_lease(self):
        def pause(day):
            self.clock.return_value += 16
            return self.full
        self.fetch.side_effect = pause
        self.assertIsNone(campus.snapshot())
        self.shared.set.assert_not_called()
        self.queue.acknowledge.assert_not_called()
        self.generations.set.assert_not_called()

    def test_partial_handoff_expires_and_never_overwrites_full_day(self):
        self.fetch.side_effect = [{'A':self.rows},{}]
        partial = campus.snapshot()
        self.recovery.set.assert_called_once_with(str(self.day), partial, {'ttl':3})
        self.recovery.get.return_value = partial
        self.assertEqual(campus.snapshot(),partial)
        self.shared.get.return_value = self.old
        self.assertEqual(campus.snapshot(),self.old)
        self.assertEqual(self.fetch.call_count,2)
        self.shared.set.assert_not_called()
        self.queue.retry_after.assert_called_once()
        self.generations.set.assert_not_called()

    def test_scheduled_and_interactive_share_a_topic_until_midnight(self):
        tomorrow = self.day + timedelta(days=1)
        campus.snapshot(tomorrow, preparing=True)
        campus.snapshot(tomorrow)
        self.clock.return_value += 24*3600
        campus.snapshot()
        topics = [c.args[0] for c in self.queue.send.call_args_list]
        self.assertEqual(topics[0],topics[1])
        self.assertNotEqual(topics[0],topics[2])

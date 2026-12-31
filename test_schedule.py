import gzip
import json
import unittest
from unittest.mock import patch
from datetime import date, datetime
from server import PACIFIC, cache, parse, schedule_response
day=date(2027,1,6)
def sample(name='1060 BAINER',length=76):
    header='January 6, 2027 5<br>&nbsp;am<tr class="dataRows"><a href="#">'+name+'</a>'
    return header+''.join(f'<td class="space-{color}" data-index="{i}"></td>' for i,color in enumerate((['white','gold','red','unknown']*19)[:length],1))
class ScheduleTests(unittest.TestCase):
    def test_only_white_is_free(self):
        self.assertEqual(parse(sample(),day)['1060'],'1000'*19)
    def test_aliases(self):
        for name,num in [('ROCK HALL','194'),('CALIFORNIA HALL','1100'),('2000E TLC','2000E')]:
            self.assertIn(num,parse(sample(name),day))
    def test_fail_closed(self):
        with self.assertRaises(ValueError): parse(sample(length=75),day)
        with self.assertRaises(ValueError): parse(sample(),date(2027,1,7))
        self.assertIsNone(parse(sample()+sample(),day)['1060'])

    @patch.dict(cache, clear=True)
    @patch('server.urllib.request.urlopen')
    def test_compressed_schedule(self, request):
        response = request.return_value.__enter__.return_value
        response.headers = {'Content-Encoding':'gzip'}
        compressed = gzip.compress(sample().encode())
        response.read.return_value = compressed[:-5]
        with self.assertRaises(ValueError):
            schedule_response('BAINER', day)
        self.assertNotIn('BAINER', cache)
        response.read.return_value = compressed
        body, _, _ = schedule_response('BAINER', day)
        self.assertEqual(json.loads(body), {'1060':'1000'*19})
        self.assertEqual(request.call_args.args[0].get_header('Accept-encoding'),'gzip')

    @patch.dict(cache, clear=True)
    @patch('server.urllib.request.urlopen')
    @patch('server.time.time')
    def test_reuse_does_not_extend_freshness(self, clock, request):
        request.return_value.__enter__.return_value.headers = {}
        request.return_value.__enter__.return_value.read.return_value = sample().encode()
        start = int(datetime(2027,1,6,12,tzinfo=PACIFIC).timestamp())
        clock.return_value = start
        body, policy, expires = schedule_response('BAINER', day)
        self.assertEqual(expires, start+300)
        self.assertEqual(json.loads(body), {'1060': '1000'*19})
        self.assertIn('max-age=60, s-maxage=240', policy)
        clock.return_value = start+289.2
        same, policy, reused_expires = schedule_response('BAINER', day)
        self.assertLessEqual(reused_expires, expires)
        self.assertGreater(reused_expires, clock.return_value)
        self.assertEqual(same, body)
        self.assertIn('max-age=10, s-maxage=0', policy)
        request.assert_called_once()
        request.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            schedule_response('BAINER', date(2027,1,7))
        clock.return_value = start+300
        with self.assertRaises(TimeoutError):
            schedule_response('BAINER', day)

    @patch.dict(cache, clear=True)
    @patch('server.urllib.request.urlopen')
    @patch('server.time.time')
    def test_future_building_lasts_24_hours_without_sliding(self, clock, request):
        start = int(datetime(2026,12,15,8,tzinfo=PACIFIC).timestamp())
        clock.return_value = start
        response = request.return_value.__enter__.return_value
        response.headers = {}
        response.read.return_value = sample().encode()
        body, policy, expires = schedule_response('BAINER', day)
        self.assertEqual(expires, start+86400)
        self.assertIn('max-age=60, s-maxage=86340', policy)
        clock.return_value += 86399
        same, _, reused = schedule_response('BAINER', day)
        self.assertEqual((same, reused), (body, expires))
        request.assert_called_once()
        clock.return_value = expires
        self.assertEqual(schedule_response('BAINER', day)[2], expires+86400)
        self.assertEqual(request.call_count, 2)

    @patch.dict(cache, clear=True)
    @patch('server.urllib.request.urlopen')
    @patch('server.time.time')
    def test_forecast_cannot_be_reused_after_pacific_midnight(self, clock, request):
        midnight = int(datetime(2027,1,6,tzinfo=PACIFIC).timestamp())
        clock.return_value = midnight-3600
        response = request.return_value.__enter__.return_value
        response.headers = {}
        response.read.return_value = sample().encode()
        self.assertEqual(schedule_response('BAINER', day)[2], midnight)
        clock.return_value = midnight
        response.read.return_value = sample().replace('space-white','space-red').encode()
        body, _, expires = schedule_response('BAINER', day)
        self.assertEqual(json.loads(body)['1060'], '0'*76)
        self.assertEqual(expires, midnight+300)
        self.assertEqual(request.call_count, 2)

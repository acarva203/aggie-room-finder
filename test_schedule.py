import gzip
import json
import unittest
from unittest.mock import patch
from datetime import date
from server import cache, parse, schedule_response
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
    @patch('server.time.monotonic')
    @patch('server.time.time')
    def test_reuse_does_not_extend_freshness(self, clock, now, request):
        request.return_value.__enter__.return_value.headers = {}
        request.return_value.__enter__.return_value.read.return_value = sample().encode()
        now.return_value = 0
        clock.return_value = 1000
        body, policy, expires = schedule_response('BAINER', day)
        self.assertEqual(expires, 1300)
        self.assertEqual(json.loads(body), {'1060': '1000'*19})
        self.assertIn('max-age=60, s-maxage=240', policy)
        now.return_value = 289.2
        clock.return_value = 1289.2
        same, policy, reused_expires = schedule_response('BAINER', day)
        self.assertLessEqual(reused_expires, expires)
        self.assertGreater(reused_expires, clock.return_value)
        self.assertEqual(same, body)
        self.assertIn('max-age=10, s-maxage=0', policy)
        request.assert_called_once()
        request.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            schedule_response('BAINER', date(2027,1,7))
        now.return_value = 300
        with self.assertRaises(TimeoutError):
            schedule_response('BAINER', day)

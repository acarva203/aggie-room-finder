import io
import json
import unittest
from datetime import datetime
from unittest.mock import Mock, patch

import campus
from test_schedule import sample


class CampusTests(unittest.TestCase):
    def setUp(self):
        self.now = int(datetime(2027, 1, 6, 12, tzinfo=campus.PACIFIC).timestamp())
        self.clock = self.enterContext(patch('campus.time.time', return_value=self.now))
        self.shared = self.enterContext(patch('campus.shared'))
        self.shared.get.return_value = None
        self.enterContext(patch('campus.CODES', {'A', 'B'}))
        self.rows = {'1060':'1'*76}

    def response(self):
        handler = Mock(wfile=io.BytesIO())
        campus.serve_today(handler)
        headers = dict(call.args for call in handler.send_header.call_args_list)
        return headers, json.loads(handler.wfile.getvalue())

    @patch('campus.fetch_campus')
    def test_shared_snapshot_preserves_original_expiry(self, fetch):
        fetch.return_value = {'A':self.rows, 'B':self.rows}
        headers, data = self.response()
        self.assertEqual(data['date'], '2027-01-06')
        self.assertEqual(data['expires'], self.now+300)
        self.assertIn('s-maxage=240', headers['Vercel-CDN-Cache-Control'])
        self.shared.set.assert_called_once_with(data['date'], data, {'ttl':300})
        self.shared.get.return_value = data
        self.clock.return_value += 180
        headers, reused = self.response()
        self.assertEqual(headers['X-Schedule-Expires'], str(self.now+300))
        self.assertIn('s-maxage=60', headers['Vercel-CDN-Cache-Control'])
        self.assertEqual(reused, data)
        fetch.assert_called_once()
        self.clock.return_value += 62
        refreshed = campus.snapshot()
        self.assertGreater(refreshed['expires'], data['expires'])
        self.assertEqual(fetch.call_count, 2)

    @patch('campus.fetch_campus')
    def test_partial_refresh_never_overwrites_complete_data(self, fetch):
        old = {'date':'2027-01-06','expires':self.now+10,'buildings':{'A':self.rows,'B':self.rows}}
        self.shared.get.return_value = old
        fetch.return_value = {'A':self.rows}
        self.assertEqual(campus.snapshot(), old)
        self.clock.return_value += 11
        headers, data = self.response()
        self.assertEqual(data['buildings'], {'A':self.rows})
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.shared.set.assert_not_called()
        fetch.return_value = {}
        handler = Mock()
        campus.serve_today(handler)
        handler.send_error.assert_called_once_with(503)

    @patch('campus.fetch_campus')
    def test_pacific_midnight(self, fetch):
        start = int(datetime(2027, 7, 1, 23, 59, 45, tzinfo=campus.PACIFIC).timestamp())
        self.clock.return_value = start
        fetch.return_value = {'A':self.rows, 'B':self.rows}
        headers, data = self.response()
        self.assertEqual(data['date'], '2027-07-01')
        self.assertEqual(data['expires'], start+15)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.clock.return_value += 15
        self.shared.get.return_value = data
        self.assertEqual(campus.snapshot()['date'], '2027-07-02')
        self.shared.get.assert_called_with('2027-07-02')

    @patch('campus.httpx2.Client')
    def test_bad_building_is_omitted(self, client):
        def post(url, data, timeout):
            body = sample() if data['bldgid']=='A' else 'not a schedule'
            return Mock(content=body.encode())
        client.return_value.__enter__.return_value.post.side_effect = post
        result = campus.snapshot()
        self.assertEqual(result['buildings'], {'A':{'1060':'1000'*19}})
        self.shared.set.assert_not_called()

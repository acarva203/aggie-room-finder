import io
import json
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, call, patch

import campus
from test_schedule import sample


class CampusTests(unittest.TestCase):
    def setUp(self):
        self.now = int(datetime(2027, 1, 6, 12, tzinfo=campus.PACIFIC).timestamp())
        self.clock = self.enterContext(patch('campus.time.time', return_value=self.now))
        self.shared = self.enterContext(patch('campus.shared'))
        self.shared.get.return_value = None
        self.recovery = self.enterContext(patch('campus.recovery'))
        self.recovery.get.return_value = None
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

    @patch('campus.fetch_campus')
    def test_morning_run_covers_seven_future_pacific_dates(self, fetch):
        self.clock.return_value = datetime(2026,12,30,6,tzinfo=campus.PACIFIC).timestamp()
        fetch.return_value = {'A':self.rows, 'B':self.rows}
        campus.prepare_week()
        days = [date(2026,12,31)+timedelta(days=n) for n in range(7)]
        self.assertEqual(fetch.call_args_list, [call(d) for d in days])
        self.assertEqual([c.args[0] for c in self.shared.set.call_args_list],
                         [d.isoformat() for d in days])
        deadlines = [c.args[2]['ttl'] for c in self.shared.set.call_args_list]
        self.assertEqual(deadlines, [18*3600] + [86400]*6)

    @patch('campus.fetch_campus')
    def test_retry_only_missing_buildings_and_continue_past_failure(self, fetch):
        complete = {'A':self.rows, 'B':self.rows}
        fetch.side_effect = [{'A':self.rows}, {'B':self.rows}, {}] + [complete]*5
        with self.assertRaisesRegex(RuntimeError, '2027-01-08'):
            campus.prepare_week()
        self.assertEqual(fetch.call_args_list[1], call(date(2027,1,7), {'B'}))
        self.assertEqual(fetch.call_args_list[-1], call(date(2027,1,13)))
        self.assertEqual(self.shared.set.call_count, 6)

    @patch('campus.fetch_campus')
    def test_fresh_search_reuses_morning_result_then_rechecks_bookings(self, fetch):
        day = date(2027,1,12)
        fetch.return_value = {'A':self.rows,'B':self.rows}
        morning = campus.snapshot(day, preparing=True)
        self.shared.get.return_value = morning
        self.clock.return_value += 3600
        handler = Mock(path='/api/day?date=2027-01-12', wfile=io.BytesIO())
        campus.serve_day(handler)
        self.assertEqual(json.loads(handler.wfile.getvalue()), morning)
        fetch.assert_called_once_with(day)
        self.clock.return_value += 23*3600
        busy = {'1060':'0'*76}
        fetch.return_value = {'A':busy,'B':self.rows}
        handler.wfile = io.BytesIO()
        campus.serve_day(handler)
        updated = json.loads(handler.wfile.getvalue())
        self.assertEqual(updated['buildings']['A'], busy)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(updated['expires'], morning['expires']+86400)

    @patch('campus.fetch_campus')
    def test_forecast_expires_at_start_of_requested_pacific_day(self, fetch):
        midnight = int(datetime(2027,7,2,tzinfo=campus.PACIFIC).timestamp())
        self.clock.return_value = midnight-8*3600
        fetch.return_value = {'A':self.rows,'B':self.rows}
        forecast = campus.snapshot(date(2027,7,2))
        self.assertEqual(forecast['expires'], midnight)
        self.shared.get.return_value = forecast
        self.clock.return_value = midnight
        today = campus.snapshot()
        self.assertEqual(today['expires'], midnight+300)
        self.assertEqual(fetch.call_count, 2)

    @patch('campus.fetch_campus')
    def test_morning_preparation_refreshes_an_evening_snapshot(self, fetch):
        fetch.return_value = {'A':self.rows,'B':self.rows}
        day = date(2027,1,10)
        self.shared.get.return_value = campus.snapshot(day)
        self.clock.return_value += 16*3600
        refreshed = campus.snapshot(day, preparing=True)
        self.assertEqual(refreshed['expires'], self.clock.return_value+86400)
        self.assertEqual(fetch.call_count, 2)

    @patch('campus.fetch_campus')
    def test_scheduled_today_check_retries_only_missing_buildings(self, fetch):
        fetch.side_effect = [{'A':self.rows}, {'B':self.rows}]
        handler = Mock(headers={'X-Prepare-Schedules':'1'}, wfile=io.BytesIO())
        campus.serve_today(handler)
        data = json.loads(handler.wfile.getvalue())
        self.assertEqual(data['expires'], self.now+300)
        self.assertEqual(set(data['buildings']), {'A','B'})
        self.assertEqual(fetch.call_args_list[-1], call(date(2027,1,6), {'B'}))
        self.shared.get.return_value = data
        self.clock.return_value += 90
        campus.serve_today(handler)
        self.assertEqual(fetch.call_count, 2)

    @patch('campus.fetch_campus')
    def test_invalid_and_out_of_range_queries_do_not_fetch(self, fetch):
        for query in ('', 'date=', 'date=2027-01-05', 'date=2027-01-14',
                      'date=20270107', 'date=2027-01-07&date=2027-01-08'):
            handler = Mock(path='/api/day?'+query)
            campus.serve_day(handler)
            handler.send_error.assert_called_once_with(400)
        fetch.assert_not_called()

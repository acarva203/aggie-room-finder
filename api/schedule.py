from http.server import BaseHTTPRequestHandler
from server import CODES, schedule_response
from datetime import date
from urllib.parse import parse_qs, urlsplit

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        args = parse_qs(urlsplit(self.path).query)
        try:
            code = args['building'][0]
            day = date.fromisoformat(args['date'][0])
            if code not in CODES:
                raise ValueError()
        except (KeyError, ValueError):
            return self.send_error(400)
        try:
            data, policy, expires = schedule_response(code, day)
        except (ValueError, OSError):
            return self.send_error(502)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', policy)
        self.send_header('X-Schedule-Expires', str(expires))
        self.end_headers()
        self.wfile.write(data)

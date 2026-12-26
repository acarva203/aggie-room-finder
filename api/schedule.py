from http.server import BaseHTTPRequestHandler
from server import schedule
from server import CODES
from datetime import date
import json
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
            data = json.dumps(schedule(code, day)).encode()
        except (ValueError, OSError):
            return self.send_error(502)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'public, max-age=0, s-maxage=60')
        self.end_headers()
        self.wfile.write(data)

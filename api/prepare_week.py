"""Private Vercel schedule target, with no public HTTP route."""
from http.server import BaseHTTPRequestHandler
from campus import prepare_week


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        prepare_week()
        self.send_response(200)
        self.end_headers()

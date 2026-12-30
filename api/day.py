from http.server import BaseHTTPRequestHandler
from campus import serve_day


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        serve_day(self)

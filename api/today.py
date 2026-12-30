from http.server import BaseHTTPRequestHandler
from campus import serve_today


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        serve_today(self)

"""Local HTTP entry point for Signal Shelf."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from backend.api import projects


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/projects":
            code, value = projects(parse_qs(url.query).get("status", [""])[0])
            body, mime = json.dumps(value).encode(), "application/json"
        elif url.path == "/":
            code, mime = 200, "text/html; charset=utf-8"
            body = (Path(__file__).parent / "frontend/index.html").read_bytes()
        else:
            return self.send_error(404)
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8796), Handler).serve_forever()

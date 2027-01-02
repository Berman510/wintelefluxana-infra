#!/usr/bin/env python3
"""Local preview of site/ with the production response headers, compression and 404 page: preview.py [port]

Only this computer can reach it (127.0.0.1). With the same Content-Security-Policy as production, anything the live
site would block is also blocked here.
"""
import gzip
import http.server
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from wtfa_common import EXPECTED_HEADERS  # noqa: E402

SITE = ROOT / "site"
TEXT = {".html", ".css", ".js", ".svg", ".xml", ".txt"}


class Handler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE), **kwargs)

    def send_head(self):
        path, status = Path(self.translate_path(self.path)), 200
        if path == SITE:  # as in production: only the root has a default page, so /docs/ is not found
            path /= "index.html"
        if not path.is_file():
            path, status = SITE / "404.html", 404
        body = path.read_bytes()
        self.send_response(status)
        self.send_header("Content-Type", self.guess_type(str(path)) + ("; charset=utf-8" if path.suffix in TEXT else ""))
        if path.suffix in TEXT and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        for name, value in EXPECTED_HEADERS.items():
            if name.lower() != "strict-transport-security":  # the preview has no HTTPS
                self.send_header(name, value)
        self.end_headers()
        return io.BytesIO(body)

    def log_message(self, *args):
        pass


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    with Server(("127.0.0.1", port), Handler) as server:
        print(f"Preview: http://127.0.0.1:{port}/  (Ctrl+C stops it)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

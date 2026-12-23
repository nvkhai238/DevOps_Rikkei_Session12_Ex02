#!/usr/bin/env python3
"""Stand-in for the app behind Nginx (React frontend, API gateway, admin...).

Usage: python3 app.py <port> <name>
GET  -> small HTML page (name=frontend/admin) or JSON (other names) that echoes
        what the app sees: its port, the path, the TCP peer address and proxy headers.
POST -> reads the body and returns its size.
GET /static/app.js -> ~300 KB of JavaScript text, to test gzip.
GET /api/export/... -> slow report export: waits ?seconds=N (default 90) before answering.
"""
import json
import sys
import time
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
NAME = sys.argv[2]
BIG_JS = "".join(f"function product{i}(){{return {{id:{i},name:'Product {i}',price:{i * 1000}}};}}\n" for i in range(5000))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _info(self):
        return {
            "service": NAME,
            "port": PORT,
            "method": self.command,
            "path": self.path,
            "remote_addr": self.client_address[0],
            "host": self.headers.get("Host"),
            "x_real_ip": self.headers.get("X-Real-IP"),
            "x_forwarded_for": self.headers.get("X-Forwarded-For"),
            "x_forwarded_proto": self.headers.get("X-Forwarded-Proto"),
        }

    def do_GET(self):
        if self.path.startswith("/api/export/"):
            seconds = float(parse_qs(urlparse(self.path).query).get("seconds", ["90"])[0])
            started = time.time()
            time.sleep(seconds)  # simulate the 90 s report generation of the Spring Boot app
            info = self._info()
            info["report"] = "sales-2026.xlsx"
            info["took_seconds"] = round(time.time() - started, 1)
            return self._send(200, json.dumps(info) + "\n", "application/json")
        if self.path == "/static/app.js":
            return self._send(200, BIG_JS, "application/javascript")
        if NAME in ("frontend", "admin"):
            title = "My E-commerce" if NAME == "frontend" else "My E-commerce Admin"
            return self._send(200, f"<!doctype html><html><head><title>{title}</title></head>"
                                   f"<body><div id=\"root\">{title} - served by {NAME} on port {PORT}, path {self.path}</div></body></html>\n",
                              "text/html; charset=utf-8")
        self._send(200, json.dumps(self._info()) + "\n", "application/json")

    def do_POST(self):
        size = int(self.headers.get("Content-Length", 0))
        remaining = size
        while remaining > 0:
            remaining -= len(self.rfile.read(min(remaining, 65536)))
        info = self._info()
        info["received_bytes"] = size
        self._send(200, json.dumps(info) + "\n", "application/json")

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[{NAME}:{PORT}] {self.client_address[0]} {fmt % args}\n")


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()

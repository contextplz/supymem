"""Single-project, single-user preview. Also ships unchanged as server.py."""
from __future__ import annotations

import contextlib
import json
import secrets
import sqlite3
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LIMIT = 1_000_000
IDLE_SECONDS = 6 * 3600


class _Page(BaseHTTPRequestHandler):
    timeout = 10
    server: Preview

    def log_message(self, *args):
        pass  # Keep private preview URLs out of terminal and application logs.

    def _respond(self, status: int, body: bytes = b""):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def _matches(self) -> bool:
        return self.path == self.server.route and self.headers.get("Host") == self.server.address

    def do_GET(self):
        if not self._matches():
            return self._respond(404)
        try:
            with contextlib.closing(sqlite3.connect(self.server.database)) as db:
                row = db.execute("SELECT version, data FROM snapshot WHERE id=1").fetchone()
                seed = json.dumps({"version": row[0], "data": json.loads(row[1])}, allow_nan=False)
        except (sqlite3.Error, ValueError, RecursionError, TypeError):
            return self._respond(500, b"Could not read your data. Check the project folder before reopening.")
        # Insert JSON in the trusted wrapper only. The generated code stays in its sandbox.
        page = self.server.page.replace("null /* local snapshot */", seed.replace("<", "\\u003c"), 1)
        self.server.touched = time.monotonic()
        self._respond(200, page.encode())

    def do_POST(self):
        if not self._matches() or self.headers.get("Origin") != "http://" + self.server.address:
            return self._respond(403)
        if self.headers.get_content_type() != "application/json":
            return self._respond(415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            version = int(self.headers.get("If-Match", ""))
            if not 0 < size <= LIMIT:
                return self._respond(413)
            data = json.dumps(json.loads(self.rfile.read(size)), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            with contextlib.closing(sqlite3.connect(self.server.database)) as db, db:
                changed = db.execute("UPDATE snapshot SET version=version+1, data=? WHERE id=1 AND version=?",
                                     (data, version)).rowcount
        except (ValueError, RecursionError, OverflowError):
            return self._respond(400)
        except sqlite3.Error:
            return self._respond(500)
        self.server.touched = time.monotonic()
        self._respond(204 if changed else 409)


class Preview(ThreadingHTTPServer):
    """One local port and database per project, with no file-serving or shell access."""

    def __init__(self, page: str, database: Path):
        self.database = database
        self.page = page
        self.route = "/" + secrets.token_urlsafe(32)
        self.touched = time.monotonic()
        if database.is_symlink():
            raise ValueError("Choose a regular project database")
        with contextlib.closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshot (id INTEGER PRIMARY KEY, version INTEGER, data TEXT)")
            db.execute("INSERT OR IGNORE INTO snapshot VALUES (1,0,'null')")
        super().__init__(("127.0.0.1", 0), _Page)
        self.address = f"127.0.0.1:{self.server_port}"
        self.url = "http://" + self.address + self.route
        self.timeout = 0.5
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.closed = threading.Event()

    def _serve(self):
        try:
            while not self.closed.is_set() and time.monotonic() - self.touched < IDLE_SECONDS:
                self.handle_request()
        finally:
            self.server_close()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.closed.set()
        self.thread.join()


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    with Preview((root / "index.html").read_text(encoding="utf-8"), root / "project.sqlite3") as preview:
        print("Private preview on this computer. Press Ctrl+C to close.", flush=True)
        if not webbrowser.open(preview.url):
            print("Open this local address in your browser", preview.url, flush=True)
        try:
            preview.thread.join()
        except KeyboardInterrupt:
            pass

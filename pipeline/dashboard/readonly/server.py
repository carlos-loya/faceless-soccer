#!/usr/bin/env python3
"""Read-only Mission Control: serves a snapshot made by export_snapshot.py, nothing else.

Read-only by construction, not by a flag: this is not ../server.py with checks added.
  * Every file of the snapshot is read into memory at start; a request can only look one
    up by its exact path, so no request ever touches the filesystem.
  * Only GET and HEAD exist. Every other method is refused with 405.
  * No subprocess, no outgoing network, no credentials, no writes.

Usage: server.py [snapshot-dir]    env: TTV_RO_HOST (0.0.0.0), TTV_RO_PORT (8770)
"""
from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

TYPES = {
    ".html": "text/html; charset=utf-8", ".json": "application/json",
    ".jsonl": "application/x-ndjson", ".md": "text/markdown; charset=utf-8",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
}

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' https: data:; "
       "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")


def load(root: Path) -> dict[str, tuple[str, bytes]]:
    """URL path -> (content type, bytes). API answers are stored as api/<name>.json."""
    files: dict[str, tuple[str, bytes]] = {}
    for p in root.rglob("*"):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        entry = (TYPES.get(p.suffix.lower(), "application/octet-stream"), p.read_bytes())
        if rel.startswith("api/") and rel.endswith(".json"):
            files["/" + rel[:-5]] = entry
        else:
            files["/" + rel] = entry
    if "/index.html" not in files:
        raise SystemExit(f"no snapshot in {root} (run export_snapshot.py first)")
    files["/"] = files["/index.html"]
    return files


class Handler(BaseHTTPRequestHandler):
    server_version = "TTVReadOnly/1.0"
    sys_version = ""
    timeout = 30
    files: dict[str, tuple[str, bytes]] = {}

    def log_message(self, *a):  # quiet
        pass

    def _send(self, code: int, ctype: str, body: bytes, head: bool = False, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _read(self, head: bool):
        hit = self.files.get(unquote(urlparse(self.path).path))
        if hit is None:
            self._send(404, "application/json", b'{"error": "not in the snapshot"}', head)
        else:
            self._send(200, hit[0], hit[1], head)

    def do_GET(self):
        self._read(head=False)

    def do_HEAD(self):
        self._read(head=True)

    def refuse(self):
        self.close_connection = True  # the request body is never read
        self._send(405, "application/json", b'{"error": "read-only: viewing only"}',
                   extra=[("Allow", "GET, HEAD"), ("Connection", "close")])

    def __getattr__(self, name):
        # http.server looks up do_<METHOD>; any method not defined above is refused.
        if name.startswith("do_"):
            return self.refuse
        raise AttributeError(name)


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "snapshot").resolve()
    Handler.files = load(root)
    host = os.environ.get("TTV_RO_HOST", "0.0.0.0")
    port = int(os.environ.get("TTV_RO_PORT", "8770"))
    print(f"read-only dashboard: {len(Handler.files)} paths on http://{host}:{port}", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()

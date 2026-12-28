#!/usr/bin/env python3
"""Prove a running read-only dashboard refuses writes and serves only the snapshot.

    python test_readonly.py http://localhost:8770
"""
import http.client
import json
import sys
from urllib.parse import urlparse

u = urlparse(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8770")
failed = 0
total = 0


def call(method, path, body=None):
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=15)
    c.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def expect(method, path, status, body=None):
    global failed, total
    total += 1
    got, _ = call(method, path, body)
    if got not in status:
        failed += 1
        print(f"FAIL {method} {path} -> {got}, wanted {status}")


# Every action the local server knows, sent for real.
ACTIONS = ["storyboard", "draft", "production", "publish", "cancel_schedule", "reschedule",
           "delete_draft", "delete_production", "delete_assets", "delete_spec", "clear_visuals",
           "gather_topics", "comments_fetch", "analytics_collect", "fetch_result", "post_packet",
           "auto_save_config", "find_topics", "daily", "auto_run"]
stem = json.loads(call("GET", "/api/state")[1])["cards"][0]["stem"]
before = call("GET", "/api/state")[1], call("GET", "/pipeline/auto/config.json")[1]
for a in ACTIONS:
    expect("POST", "/api/action", (405,), json.dumps({"action": a, "stem": stem}))
for method in ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "PROPFIND", "MADEUP"]:
    for path in ["/", "/api/action", "/api/entity/spain", "/pipeline/auto/config.json"]:
        expect(method, path, (405,), "{}" if method in ("POST", "PUT", "PATCH") else None)
# No way to the repo, the server's own code, keys or videos.
for path in ["/.env", "/pipeline/.secrets/yt_upload_token.json", "/pipeline/dashboard/server.py",
             "/server.py", "/../server.py", "/%2e%2e/%2e%2e/etc/passwd", "//etc/passwd",
             "/api/job?id=x", f"/out/published/{stem}.mp4", "/CLAUDE.md"]:
    expect("GET", path, (404,))
# The pages themselves work, and nothing changed.
for path in ["/", "/api/state", "/api/overview", "/api/analytics", "/api/entities",
             "/api/scheduled", "/api/meta"]:
    expect("GET", path, (200,))
    expect("HEAD", path, (200,))
total += 1
if before != (call("GET", "/api/state")[1], call("GET", "/pipeline/auto/config.json")[1]):
    failed += 1
    print("FAIL the data changed")
print(f"{total - failed}/{total} checks passed against {u.geturl()}")
sys.exit(1 if failed else 0)

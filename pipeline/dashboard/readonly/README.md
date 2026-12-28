# Read-only Mission Control

A frozen, view-only copy of the dashboard for the home cluster. The local dashboard
(`bash pipeline/dashboard/run.sh`) is unchanged.

| File | What it does |
|---|---|
| `export_snapshot.py` | Freezes what the dashboard shows into `out/snapshot/` (git-ignored). No videos, no keys; stops if a key or token appears |
| `server.py` | Serves that folder. GET and HEAD only; no subprocess, no outgoing calls, no writes |
| `overlay.html` | Hides the buttons in the copy and shows the snapshot date |
| `test_readonly.py` | Checks a running copy refuses every write |
| `push_image.py` | Puts server + snapshot in the cluster registry (no Docker needed) |

Look at it on this PC:

```bash
uv run --with pillow python pipeline/dashboard/readonly/export_snapshot.py
uv run python pipeline/dashboard/readonly/server.py out/snapshot     # http://localhost:8770
uv run python pipeline/dashboard/readonly/test_readonly.py http://localhost:8770
```

Stop the local dashboard first (same port), or set `TTV_RO_PORT`.

## Put newer data on the cluster

```bash
uv run --with pillow python pipeline/dashboard/readonly/export_snapshot.py
uv run python pipeline/dashboard/readonly/push_image.py out/snapshot 192.168.1.126:30500 <today>
```

Then put the printed image line in `apps/tikitaka-dashboard/tikitaka-dashboard.yaml` in
`carlos-loya/pi-cluster` and push.

## Not in the copy

Videos, the YouTube schedule (it needs a live sign-in), jobs, VoiceBox, and every button that
renders, uploads, posts, edits, deletes, fetches or calls Claude.

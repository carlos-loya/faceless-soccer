#!/usr/bin/env python3
"""Freeze what the local dashboard shows into a folder that readonly/server.py can serve.

Reads the repo and calls the local dashboard's own builders, so the numbers match. It calls
no paid or outside API (the YouTube schedule is left out) and copies no video. It stops if
any value from .env or pipeline/.secrets shows up in the output.

    uv run --with pillow python pipeline/dashboard/readonly/export_snapshot.py \
        [--repo DIR] [--out DIR]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
THUMB = 320  # longest side of an entity picture, px


def load_dashboard(repo: Path):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("ttv_dashboard",
                                                  repo / "pipeline" / "dashboard" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._voicebox_online = lambda: False  # a fact about this PC, not about the channel
    mod._cron_live = lambda: False
    return mod


def put(out: Path, rel: str, data) -> None:
    target = out / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        data = json.dumps(data, ensure_ascii=False)
    target.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def thumbnail(src: Path) -> bytes:
    import io

    from PIL import Image, ImageOps

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((THUMB, THUMB))
        buf = io.BytesIO()
        if src.suffix.lower() == ".png":
            im.save(buf, "PNG", optimize=True)
        else:
            im.convert("RGB").save(buf, "JPEG", quality=78)
    return buf.getvalue()


def secret_values(repo: Path) -> set[str]:
    found: set[str] = set()
    env = repo / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                found.add(line.split("=", 1)[1].strip().strip("\"'"))

    def walk(node, key=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str) and re.search(r"token|secret|client_id|key", key, re.I):
            if not node.startswith("http"):
                found.add(node)

    for p in (repo / "pipeline" / ".secrets").glob("*.json"):
        walk(json.loads(p.read_text(encoding="utf-8")))
    return {v for v in found if len(v) >= 12}


def check_no_secrets(out: Path, repo: Path) -> int:
    secrets = [v.encode() for v in secret_values(repo)]
    shapes = re.compile(rb"AIza[0-9A-Za-z_-]{35}|ya29\.[0-9A-Za-z_-]{20}|sk_[0-9a-f]{40}|GOCSPX-")
    for p in out.rglob("*"):
        if p.is_file():
            blob = p.read_bytes()
            if any(s in blob for s in secrets) or shapes.search(blob):
                raise SystemExit(f"STOP: a key or token is in {p.relative_to(out)}")
    return len(secrets)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=HERE.parents[2], help="repo with the data")
    ap.add_argument("--out", type=Path, help="default: <repo>/out/snapshot")
    args = ap.parse_args()
    repo = args.repo.resolve()
    out = (args.out or repo / "out" / "snapshot").resolve()
    if out.exists():
        if not (out / "index.html").exists() and any(out.iterdir()):
            raise SystemExit(f"{out} is not an old snapshot; not deleting it")
        shutil.rmtree(out)

    d = load_dashboard(repo)
    today = date.today().isoformat()

    state = d.build_state()
    state["jobs"] = []
    overview = d._build_overview()
    analytics = d._build_analytics()
    entities = d._build_entities()

    # Entity pictures that live in the repo become small thumbnails; web ones stay links.
    def localise(url):
        if not url or url.startswith(("http:", "https:", "data:")):
            return url
        src = (repo / url).resolve()
        if not src.is_relative_to(repo / "assets") or not src.is_file():
            return None
        suffix = ".png" if src.suffix.lower() == ".png" else ".jpg"
        rel = "thumbs/" + re.sub(r"[^A-Za-z0-9_.-]", "_", src.stem) + suffix
        if not (out / rel).exists():
            try:
                put(out, rel, thumbnail(src))
            except OSError:
                return None
        return rel

    for card in entities["entities"]:
        card["image_url"] = localise(card["image_url"])
        path = repo / "kb" / "entities" / f"{card['slug']}.json"
        if not path.exists():
            continue
        full = json.loads(path.read_text(encoding="utf-8"))
        if full.get("image"):
            full["image"]["url"] = localise(full["image"].get("url"))
        put(out, f"api/entity/{card['slug']}.json", full)

    put(out, "api/state.json", state)
    put(out, "api/overview.json", overview)
    put(out, "api/analytics.json", analytics)
    put(out, "api/entities.json", entities)
    put(out, "api/scheduled.json", {"items": []})

    # Files the page reads straight from the repo tree. This list is the whole list.
    plain = ["pipeline/auto/config.json", "out/auto/processed.jsonl", "out/comments/unreplied.json"]
    plain += [t["path"] for t in state["topics"]]
    plain += [c["storyboard"]["html"] for c in state["cards"] if c["storyboard"]]
    for rel in plain:
        if (repo / rel).is_file():
            put(out, rel, (repo / rel).read_bytes())

    collected = max((str(v.get("collected_ts") or "")
                     for v in analytics["videos"]), default="")[:10]
    put(out, "api/meta.json", {"snapshot": today, "analytics_as_of": collected})

    html = (repo / "pipeline" / "dashboard" / "index.html").read_text(encoding="utf-8")
    overlay = (HERE / "overlay.html").read_text(encoding="utf-8")
    label = f"Read-only · snapshot {today}" + (f" · analytics {collected}" if collected else "")
    head, sep, tail = html.rpartition("</body>")
    if not sep:
        raise SystemExit("index.html has no </body>")
    put(out, "index.html", head + overlay.replace("__LABEL__", label) + sep + tail)

    # Pictures the page itself shows (the logo), shrunk the same way.
    for rel in set(re.findall(r"assets/[A-Za-z0-9_./-]+\.(?:png|jpe?g)", html)):
        if (repo / rel).is_file():
            put(out, rel, thumbnail(repo / rel))

    checked = check_no_secrets(out, repo)
    files = [p for p in out.rglob("*") if p.is_file()]
    print(f"{out}\n{len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB; "
          f"{len(state['cards'])} videos, {len(analytics['videos'])} with analytics, "
          f"{len(entities['entities'])} entities; checked against {checked} secret values: none found")


if __name__ == "__main__":
    main()

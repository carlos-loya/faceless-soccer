#!/usr/bin/env python3
"""Build the read-only dashboard image and put it in the cluster's registry, without Docker.

The image is python:alpine (arm64, for the Pis) plus one layer with server.py and the snapshot.
Nothing is run at build time, so no emulation is needed.

    python push_image.py <snapshot-dir> <registry host:port> <tag>
"""
import gzip
import hashlib
import io
import json
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

HERE = Path(__file__).resolve().parent
NAME = "tikitaka-dashboard"
BASE_REPO, BASE_TAG, ARCH = "library/python", "3.13-alpine", "arm64"
HUB = "https://registry-1.docker.io/v2/"
ACCEPT = ", ".join(["application/vnd.oci.image.index.v1+json",
                    "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json"])


def req(url, method="GET", headers=None, data=None):
    r = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(r, timeout=300) as resp:
        return resp.status, resp.headers, resp.read()


def digest(b):
    return "sha256:" + hashlib.sha256(b).hexdigest()


def layer(snapshot: Path):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        def add(name, data=None):
            info = tarfile.TarInfo(name)
            info.mode = 0o755 if data is None else 0o644
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        add("app")
        add("app/server.py", (HERE / "server.py").read_bytes().replace(b"\r\n", b"\n"))
        add("app/snapshot")
        for p in sorted(snapshot.rglob("*")):
            name = "app/snapshot/" + p.relative_to(snapshot).as_posix()
            add(name, None if p.is_dir() else p.read_bytes())
    tarred = raw.getvalue()
    return gzip.compress(tarred, mtime=0), digest(tarred)


def main():
    snapshot, registry, tag = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    repo = f"http://{registry}/v2/{NAME}/"

    token = json.loads(req("https://auth.docker.io/token?service=registry.docker.io"
                           f"&scope=repository:{BASE_REPO}:pull")[2])["token"]
    auth = {"Authorization": f"Bearer {token}", "Accept": ACCEPT}
    index = json.loads(req(f"{HUB}{BASE_REPO}/manifests/{BASE_TAG}", headers=auth)[2])
    child = next(m for m in index["manifests"]
                 if m["platform"].get("architecture") == ARCH and m["platform"]["os"] == "linux")
    manifest = json.loads(req(f"{HUB}{BASE_REPO}/manifests/{child['digest']}", headers=auth)[2])
    config = json.loads(req(f"{HUB}{BASE_REPO}/blobs/{manifest['config']['digest']}", headers=auth)[2])

    def upload(blob_digest, fetch):
        try:
            req(repo + "blobs/" + blob_digest, "HEAD")
            return
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        blob = fetch()
        assert digest(blob) == blob_digest, "download does not match its digest"
        _, headers, _ = req(repo + "blobs/uploads/", "POST")
        loc = urljoin(repo, headers["Location"])
        loc += ("&" if "?" in loc else "?") + "digest=" + blob_digest
        req(loc, "PUT", {"Content-Type": "application/octet-stream"}, blob)
        print(f"  pushed {blob_digest[:19]} ({len(blob) / 1e6:.1f} MB)")

    for lay in manifest["layers"]:
        upload(lay["digest"], lambda d=lay["digest"]: req(f"{HUB}{BASE_REPO}/blobs/{d}",
                                                          headers={"Authorization": auth["Authorization"]})[2])

    gz, diff_id = layer(snapshot)
    upload(digest(gz), lambda: gz)
    config["rootfs"]["diff_ids"].append(diff_id)
    config.setdefault("history", []).append({"created_by": "push_image.py: server.py + snapshot"})
    config["config"].update({"WorkingDir": "/app", "User": "65534:65534",
                             "Cmd": ["python", "-B", "-u", "server.py", "snapshot"]})
    cfg = json.dumps(config).encode()
    upload(digest(cfg), lambda: cfg)

    mtype = manifest.get("mediaType", "application/vnd.oci.image.manifest.v1+json")
    oci = "oci" in mtype
    manifest["config"].update({"digest": digest(cfg), "size": len(cfg)})
    manifest["layers"].append({
        "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip" if oci
        else "application/vnd.docker.image.rootfs.diff.tar.gzip",
        "digest": digest(gz), "size": len(gz)})
    manifest.pop("annotations", None)
    body = json.dumps(manifest).encode()
    req(repo + "manifests/" + tag, "PUT", {"Content-Type": mtype}, body)
    print(f"{registry}/{NAME}:{tag}@{digest(body)}")


if __name__ == "__main__":
    main()

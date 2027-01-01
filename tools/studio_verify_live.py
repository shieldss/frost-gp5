"""Verify the published static editor against its staged immutable asset graph."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(stage):
    worker = (stage / "sw.js").read_bytes()
    prefix = re.search(rb"^const ASSETS = (\[.*\]);$", worker, re.M)
    if not prefix:
        raise ValueError("Staged service worker has no asset graph")
    graph = json.loads(prefix[1])
    if not graph or len({p for p, _ in graph}) != len(graph):
        raise ValueError("Missing or duplicated shell assets")
    for path, digest in graph:
        rel = Path(path)
        if rel.is_absolute() or ".." in rel.parts or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid shell asset")
        if sha((stage / rel).read_bytes()) != digest:
            raise ValueError("Staged asset does not match manifest")
    return {"version.json": sha((stage / "version.json").read_bytes()),
            "sw.js": sha(worker), **dict(graph)}


def read_digest(base, path, run):
    target = urljoin(base.rstrip("/") + "/", quote(path, safe="/")) + "?verify=" + run
    with urlopen(Request(target, headers={"Cache-Control": "no-cache"}), timeout=15) as response:
        return sha(response.read())


def verify(stage, base, attempts=6, interval=5):
    assets = manifest(stage)
    pending = dict(assets)
    # CDN propagation can lag the deploy action. First confirm the new shell
    # identity; then check every declared asset once, retry only mismatches.
    for attempt in range(attempts):
        nonce = str(time.time_ns())
        identity = [p for p in ("version.json", "sw.js") if p in pending]
        def check(path):
            try:
                return path, read_digest(base, path, nonce) == assets[path]
            except (OSError, ValueError):
                return path, False
        for path, ok in map(check, identity):
            if ok:
                pending.pop(path, None)
        if not any(p in pending for p in ("version.json", "sw.js")):
            with ThreadPoolExecutor(max_workers=12) as pool:
                for path, ok in pool.map(check, list(pending)):
                    if ok:
                        pending.pop(path, None)
        if not pending:
            # A second identity check prevents a successful report after a
            # concurrent change while the asset reads were underway.
            if all(ok for _, ok in map(check, ("version.json", "sw.js"))):
                print(f"Verified live Studio version, service worker and all {len(assets)-2} shell assets.")
                return
            pending = dict(assets)
        if attempt + 1 < attempts:
            time.sleep(interval)
    raise RuntimeError(f"Live editor differs from staged assets ({len(pending)} mismatches).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    verify(args.stage, args.base)

"""Classify the complete candidate diff; only Joel's fork may use the Studio lane."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

FORK = "shieldss/frost-gp5"
ZERO = "0" * 40
SEMVER = re.compile(rb"export const VERSION = '(\d+\.\d+\.\d+)';")
# Shared device protocol, preset/file layout, DSP/catalog, conversion and
# flasher code merit the full Host suite even though some live in web/.
PROTECTED = {
    "audio_input.js", "ble.js", "chain_paths.js", "chocolate.js",
    "controller_view.js", "convert_worker.js", "demo_store.js", "dsp_cost.js",
    "effects.json", "effects-48k.json", "firmware.js", "gain_filters.js",
    "global_eq.js", "input_panel.js", "ir.js", "ir_blend.js", "live.js",
    "model_library.js", "pedal.js", "setlist.js", "setlist_view.js",
    "sim.js", "stock_view.js", "store.js", "stored_units.js",
}
PROTECTED_DIRS = {"converter", "firmware", "flasher", "native"}
WEB_SUFFIXES = {".js", ".mjs", ".css", ".html", ".json", ".svg", ".png",
                ".webp", ".webmanifest", ".md"}
WEB_TEST_SUFFIXES = {".js", ".mjs", ".json"}


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def ancestor(base, head):
    return subprocess.run(["git", "merge-base", "--is-ancestor", base, head],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def valid_commit(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) and value != ZERO


def comparison_base(event, name, repository, head, ref):
    if repository != FORK or not valid_commit(head):
        return None
    if name == "pull_request":
        pr = event["pull_request"]
        # The PR checkout is GitHub's test merge; examine its entire delta from
        # the actual base and verify both original parents are represented.
        if (pr["base"]["ref"] != "main" or pr["head"]["repo"]["full_name"] != FORK):
            return None
        base = pr["base"]["sha"]
        tip = pr["head"]["sha"]
        if valid_commit(base) and valid_commit(tip) and ancestor(base, head) and ancestor(tip, head):
            return base
        return None
    if name == "push" and event.get("after") == head and ref.startswith("refs/heads/"):
        if ref == "refs/heads/main":
            base = event.get("before")
        else:
            # A one-commit push to a feature branch must not hide earlier
            # firmware changes on that same branch.
            base = git("merge-base", "refs/remotes/origin/main", head).decode().strip()
        if valid_commit(base) and ancestor(base, head):
            return base
    return None


def version_at(commit):
    match = SEMVER.search(git("show", commit + ":web/app.js"))
    return match[1] if match else None


def only_cache_version(old_sha, new_sha, old_version, new_version):
    if not (old_version and new_version and old_version != new_version):
        return False
    before = git("cat-file", "blob", old_sha)
    after = git("cat-file", "blob", new_sha)
    old = b"?v=" + old_version
    new = b"?v=" + new_version
    return old in before and before.replace(old, new) == after


def fast_diff(base, head):
    """Return false on unknown/deleted non-Studio paths or unsafe Git modes."""
    changes = git("diff", "--raw", "--no-abbrev", "--no-renames", "-z", base, head).split(b"\0")
    if changes[-1] != b"" or len(changes) < 3 or len(changes) % 2 != 1:
        return False
    old_version, new_version = version_at(base), version_at(head)
    for i in range(0, len(changes)-1, 2):
        mode1, mode2, old, new, status = changes[i].decode("ascii").lstrip(":").split()
        path = changes[i+1].decode("utf-8")
        # Only ordinary source/assets; no executable, symlink, mode changes
        # or submodule. Rename detection is off so both paths are evaluated.
        if status not in {"A", "M", "D"} or any(
            mode not in {"000000", "100644"} for mode in (mode1, mode2)
        ):
            return False
        p = Path(path)
        if path in {"docs/Website Guide.md", "tests/test_web_modules.py"}:
            continue
        if path.startswith("tests/js/") and p.suffix in WEB_TEST_SUFFIXES:
            continue
        if not path.startswith("web/") or p.suffix.lower() not in WEB_SUFFIXES:
            return False
        rel = p.relative_to("web")
        if rel.parts[0] in PROTECTED_DIRS or rel.as_posix() in PROTECTED:
            # Never fast-track a native/firmware data change; allow solely
            # the coordinated cache-busting URL version in existing JS.
            if status != "M" or p.suffix != ".js" or not only_cache_version(old, new, old_version, new_version):
                return False
    return True


def choose(event, name, repository, head, ref):
    try:
        base = comparison_base(event, name, repository, head, ref)
        return "studio" if base and fast_diff(base, head) else "full"
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        # A shallow/missing/unexpected diff, failed fetch, or malformed event
        # cannot result in a bypass of any full Host test.
        return "full"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_PATH"))
    args = parser.parse_args()
    try:
        event = json.loads(Path(args.event).read_text(encoding="utf-8"))
        lane = choose(event, os.environ.get("GITHUB_EVENT_NAME"), os.environ.get("GITHUB_REPOSITORY"),
                      git("rev-parse", "HEAD").decode().strip(), os.environ.get("GITHUB_REF", ""))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        lane = "full"
    print(lane)


if __name__ == "__main__":
    main()

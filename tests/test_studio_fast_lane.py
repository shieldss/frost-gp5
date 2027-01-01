"""Exercise the lane classifier on real temporary Git histories."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from studio_fast_lane import FORK, ZERO, choose, fast_diff


class StudioFastLaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = Path.cwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, self.old)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Fixture")
        self.put("web/app.js", "export const VERSION = '1.21.27';\n")
        self.put("web/pedal.js", "import './x.js?v=1.21.27';\n")
        self.put("web/live.js", "import './x.js?v=1.21.27';\n")
        self.put("web/effects.json", "{}")
        self.put("firmware/dsp/a.c", "before")
        self.put("web/style.css", "body {}")
        self.base = self.commit()
        self.git("update-ref", "refs/remotes/origin/main", self.base)

    def git(self, *args):
        return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL).decode().strip()

    def put(self, name, text):
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-m", "fixture", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def check_push(self, head, before=None, ref="refs/heads/main", repo=FORK):
        return choose({"before": self.base if before is None else before, "after": head},
                      "push", repo, head, ref)

    def test_ui_and_cache_only_transport_change(self):
        self.put("web/app.js", "export const VERSION = '1.21.28';\nconsole.log('ui');")
        self.put("web/pedal.js", "import './x.js?v=1.21.28';\n")
        self.put("web/live.js", "import './x.js?v=1.21.28';\n")
        self.put("web/style.css", "body {color: red}")
        self.put("tests/js/ui.mjs", "console.log('test')")
        self.put("docs/Website Guide.md", "Updated UI")
        head = self.commit()
        self.assertEqual(self.check_push(head), "studio")

    def test_shared_changes_never_fast(self):
        for name in ("firmware/dsp/a.c", "web/effects.json", "web/pedal.js", "web/live.js",
                     "web/firmware/manifest.json", "web/flasher/flash.js", "web/native/files.js",
                     "tools/prepare_pages.mjs", ".github/workflows/host.yml", "tests/test_engine.py"):
            with self.subTest(name=name):
                self.git("reset", "--hard", self.base)
                self.put(name, "changed")
                self.assertEqual(self.check_push(self.commit()), "full")

    def test_version_bump_does_not_mask_semantic_change(self):
        self.put("web/app.js", "export const VERSION = '1.21.28';\n")
        self.put("web/pedal.js", "import './x.js?v=1.21.28';\nalert(1)")
        self.assertEqual(self.check_push(self.commit()), "full")

    def test_rename_from_shared_path_and_symlink(self):
        self.git("mv", "firmware/dsp/a.c", "web/stolen.js")
        self.assertEqual(self.check_push(self.commit()), "full")
        self.git("reset", "--hard", self.base)
        Path("web/link.js").symlink_to("../firmware/dsp/a.c")
        self.assertEqual(self.check_push(self.commit()), "full")

    def test_branch_push_uses_entire_delta(self):
        self.git("switch", "-c", "feat/mixed")
        self.put("firmware/dsp/a.c", "changed")
        previous = self.commit()
        self.put("web/style.css", "body {color: blue}")
        head = self.commit()
        self.assertEqual(self.check_push(head, previous, "refs/heads/feat/mixed"), "full")

    def test_clean_branch_and_pr_merge(self):
        self.git("switch", "-c", "feat/ui")
        self.put("web/style.css", "body {color: red}")
        head = self.commit()
        self.assertEqual(self.check_push(head, ZERO, "refs/heads/feat/ui"), "studio")
        self.git("switch", "main")
        self.git("merge", "--no-ff", "feat/ui", "-m", "merge fixture")
        merge = self.git("rev-parse", "HEAD")
        event = {"pull_request": {"base": {"ref": "main", "sha": self.base},
                                  "head": {"sha": head, "repo": {"full_name": FORK}}}}
        self.assertEqual(choose(event, "pull_request", FORK, merge, "refs/pull/1/merge"), "studio")
        event["pull_request"]["head"]["repo"]["full_name"] = "other/fork"
        self.assertEqual(choose(event, "pull_request", FORK, merge, "refs/pull/1/merge"), "full")

    def test_uncertain_or_wrong_repo_full(self):
        self.put("web/style.css", "body{color:red}")
        head = self.commit()
        self.assertEqual(self.check_push(head, repo="freelender/frost-gp5"), "full")
        self.assertEqual(self.check_push(head, before=ZERO), "full")
        self.assertEqual(self.check_push(head, before="1"*40), "full")
        self.assertEqual(choose({}, "workflow_dispatch", FORK, head, "refs/heads/main"), "full")
        with patch("studio_fast_lane.git", side_effect=OSError("unavailable")):
            self.assertEqual(self.check_push(head, ref="refs/heads/feat/ui"), "full")
        self.assertFalse(fast_diff(self.base, self.base))


if __name__ == "__main__":
    unittest.main()

"""Run the actual Pages workflow guard scripts with synthetic GitHub/live-site state."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/pages.yml").read_text()
SHA = "1" * 40


def step_script(step):
    lines = WORKFLOW.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == f"id: {step}")
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body = []
    for line in lines[run+1:]:
        if line and not line.startswith("          "):
            break
        body.append(line[10:])
    return "\n".join(body)


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "bash and jq needed")
class StudioPagesGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bindir = self.root / "bin"
        self.bindir.mkdir()
        self.env = {
            **os.environ, "PATH": str(self.bindir) + os.pathsep + os.environ["PATH"],
            "GITHUB_OUTPUT": str(self.root / "output"),
            "RUNNER_TEMP": str(self.root), "EVENT": "workflow_run",
            "GH_REPO": "shieldss/frost-gp5", "GITHUB_RUN_ID": "123",
            "FIX_SHA": SHA, "FIX_MAIN": SHA,
            "FIX_PRS": json.dumps([{"merged_at": "then", "merge_commit_sha": SHA,
                                    "base": {"ref": "main", "repo": {"full_name": "shieldss/frost-gp5"}}}]),
            "FIX_FIRMWARE": '[{"file": ""}]',
            "FIX_LIVE_VERSION": '{"version": "1.21.27", "build": "old"}',
        }
        stage = self.root / "frost-pages"
        stage.mkdir()
        (stage / "version.json").write_text('{"version": "1.21.28", "build": "new"}')
        self.stub("git", 'case "$1" in rev-parse) echo "$FIX_SHA";; ls-remote) printf "%s\\trefs/heads/main\\n" "$FIX_MAIN";; *) exit 1;; esac')
        self.stub("gh", 'printf "%s\\n" "$FIX_PRS"')
        self.stub("curl", 'case "$*" in *firmware/manifest.json*) printf "%s\\n" "$FIX_FIRMWARE";; *version.json*) printf "%s\\n" "$FIX_LIVE_VERSION";; *) exit 1;; esac')

    def stub(self, name, code):
        path = self.bindir / name
        path.write_text("#!/bin/sh\n" + code + "\n")
        path.chmod(0o755)

    def run_step(self, step, success=True):
        output = self.root / "output"
        output.unlink(missing_ok=True)
        p = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step_script(step)],
                           env=self.env, capture_output=True, text=True)
        if success:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        else:
            self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        return output.read_text() if output.exists() else ""

    def test_scope_only_exact_merged_pr(self):
        self.assertIn("publish=true", self.run_step("scope"))
        self.env["FIX_MAIN"] = "2"*40
        self.assertIn("publish=false", self.run_step("scope"))
        self.env["FIX_MAIN"] = SHA
        self.env["FIX_PRS"] = "[]"
        self.assertIn("publish=false", self.run_step("scope"))

    def test_editor_stale_same_build_and_manual_firmware(self):
        self.assertIn("publish=true", self.run_step("editor"))
        self.env["FIX_LIVE_VERSION"] = '{"version": "1.21.28", "build": "new"}'
        self.assertIn("publish=false", self.run_step("editor"))
        self.env["FIX_LIVE_VERSION"] = '{"version": "1.21.27", "build": "old"}'
        self.env["FIX_FIRMWARE"] = '[{"file": "firmware.bin"}]'
        self.assertIn("publish=false", self.run_step("editor"))
        self.env["FIX_FIRMWARE"] = '[{"file": ""}]'
        self.env["FIX_MAIN"] = "2"*40
        self.assertNotIn("publish=true", self.run_step("editor", success=False))

    def test_invalid_manifest_fails_closed_and_manual_unchanged(self):
        self.env["FIX_FIRMWARE"] = '[{"unexpected": "missing file"}]'
        self.assertNotIn("publish=true", self.run_step("editor", success=False))
        self.env["EVENT"] = "workflow_dispatch"
        self.assertIn("publish=true", self.run_step("scope"))
        self.assertIn("publish=true", self.run_step("editor"))


if __name__ == "__main__":
    unittest.main()

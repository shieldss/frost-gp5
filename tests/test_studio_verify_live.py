from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from studio_verify_live import verify


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class LiveVerifyTests(unittest.TestCase):
    def test_exact_graph_and_stale_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staged = root / "stage"
            live = root / "live"
            staged.mkdir()
            live.mkdir()
            content = b"const editor = true;\n"
            digest = hashlib.sha256(content).hexdigest()
            worker = "const ASSETS = " + json.dumps([["app.js", digest]]) + ";\n"
            for place in (staged, live):
                (place / "app.js").write_bytes(content)
                (place / "sw.js").write_text(worker)
                (place / "version.json").write_text('{"version":"1.21.28","build":"fixture"}')
            server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(live)))
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/"
                verify(staged, base, attempts=1)
                (live / "app.js").write_bytes(b"stale")
                with self.assertRaisesRegex(RuntimeError, "1 mismatches"):
                    verify(staged, base, attempts=1)
                (staged / "app.js").write_bytes(b"tampered")
                with self.assertRaisesRegex(ValueError, "Staged asset"):
                    verify(staged, base, attempts=1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()

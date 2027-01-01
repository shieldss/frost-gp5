"""Smoke the staged editor in real Chromium, with the built-in simulated pedal."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def smoke(stage, chrome):
    from playwright.sync_api import sync_playwright

    version = json.loads((stage / "version.json").read_text())
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(stage)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chrome, headless=True)
            for width, skin in ((1440, "virtual-rig"), (390, "frost"), (320, "virtual-rig")):
                context = browser.new_context(viewport={"width": width, "height": 850})
                # No external API, no telemetry, no MIDI or live media. Demo
                # mode in an isolated profile exercises the shipped app.
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
                context.add_init_script(f"localStorage.setItem('frost.skin', {json.dumps(skin)})")
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(url + "?demo=48k#live")
                page.locator("#live-panel").wait_for(state="visible", timeout=30000)
                page.wait_for_function("document.querySelectorAll('#chain-strip .block').length > 0")
                assert page.locator("#version").text_content() == version["version"]
                page.wait_for_function("document.querySelector('#status').dataset.kind === 'demo'")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), f"Viewport overflow at {width}"
                page.evaluate("location.hash='#presets'")
                page.locator("#view-presets").wait_for(state="visible")
                page.evaluate("location.hash='#live'")
                page.locator("#live-panel").wait_for(state="visible")
                assert not errors, errors
                context.close()
                print(f"{skin} at {width}px: editor, simulated chain and navigation passed")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--chrome", required=True)
    args = parser.parse_args()
    if not args.chrome:
        parser.error("A real Chrome executable is required")
    smoke(args.stage.resolve(), args.chrome)


if __name__ == "__main__":
    main()

"""Optional browser integration tests against a synthetic viewer on loopback."""

import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest


QA = Path(__file__).resolve().parents[1] / "skills/parallel-mobile-testing/scripts/qa.py"

# The outer page deliberately repeats a label. Only the app should be counted.
ROOT = """<p>Pine Ridge</p><iframe title="SwiftUI simulator" src="/simulator"
          width="900" height="760"></iframe>"""
APP = """<p>No saved trails</p><p hidden>Pine Ridge</p>
<button onclick="document.body.innerHTML='<p>Trail saved</p><p>Pine Ridge</p>'">Save trail</button>
<button onclick="window.frameElement.remove()">Reset</button>"""
VIEWER = f"""<select aria-label="Screen size"
  onchange="document.querySelector('main').setAttribute('aria-label', this.value + ' preview')">
<option>Phone</option><option>Full window</option></select>
<main aria-label="Phone preview"><iframe width="400" height="500"
  srcdoc="{html.escape(APP, quote=True)}"></iframe></main>"""


class Viewer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = {"/": ROOT, "/simulator": VIEWER}.get(self.path)
        if body is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())


@unittest.skipUnless(importlib.util.find_spec("playwright"), "optional Playwright dependency")
class PreviewBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.env = dict(os.environ, HOME=tmp.name, PYTHONPATH="")
        probe = subprocess.run(
            [sys.executable, "-B", "-c",
             "from playwright.sync_api import sync_playwright\n"
             "with sync_playwright() as pw: pw.chromium.launch(channel='chrome').close()"],
            capture_output=True, env=cls.env, cwd=tmp.name, timeout=30,
        )
        if probe.returncode:
            raise unittest.SkipTest("system Chrome unavailable for preview tests")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Viewer)
        cls.addClassCleanup(cls.server.server_close)
        thread = Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def replay(self, steps, expected_code):
        with tempfile.TemporaryDirectory() as home:
            plan = Path(home) / "plan.json"
            plan.write_text(json.dumps({"steps": steps}))
            result = subprocess.run(
                [sys.executable, "-B", QA, "preview", "--port", str(self.server.server_port),
                 "--channel", "chrome", "--timeout", "2", "--plan", plan],
                env=dict(self.env, HOME=home), cwd=home, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, expected_code, result.stdout + result.stderr)
            reports = list(Path(home).rglob("preview-*/report.json"))
            self.assertEqual(len(reports), 1)
            raw = reports[0].read_text()
            for private in ("Pine Ridge", "No saved trails", "127.0.0.1", "Save trail"):
                self.assertNotIn(private, raw + result.stdout + result.stderr)
            data = json.loads(raw)
            self.assertEqual(data["kind"], "cloud-preview")
            self.assertEqual(data["mode"], "Full window")
            self.assertEqual(data["status"], ["PASS", "FAIL", "BLOCKED"][expected_code])
            return data["steps"]

    def test_only_visible_in_app_matches_count(self):
        rows = self.replay([
            {"expect": "No saved trails"},
            {"count": {"text": "Pine Ridge", "equals": 0}},
            {"tap": "Save trail"},
            {"expect": "Trail saved"},
            {"count": {"text": "Pine Ridge", "equals": 1}},
            {"count": {"text": "No saved trails", "equals": 0}},
        ], 0)
        self.assertEqual([r["status"] for r in rows], ["PASS"] * 6)
        self.assertEqual([r["observed"] for r in rows if r["action"] == "count"], [0, 1, 0])

    def test_count_mismatch_fails(self):
        rows = self.replay([
            {"tap": "Save trail"}, {"count": {"text": "Pine Ridge", "equals": 2}},
        ], 1)
        self.assertEqual(rows[-1]["status"], "FAIL")
        self.assertEqual((rows[-1]["expected"], rows[-1]["observed"]), (2, 1))

    def test_detached_app_blocks_followup(self):
        rows = self.replay([{"tap": "Reset"}, {"expect": "Pine Ridge"}], 2)
        self.assertEqual(rows[-1]["status"], "BLOCKED")

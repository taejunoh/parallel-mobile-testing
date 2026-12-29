"""Optional browser integration tests against a synthetic viewer on loopback."""

import hashlib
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
             "with sync_playwright() as pw:\n"
             "    print(pw.chromium.executable_path)\n"
             "    pw.chromium.launch(channel='chrome').close()"],
            capture_output=True, env=cls.env, cwd=tmp.name, timeout=30,
        )
        if probe.returncode:
            raise unittest.SkipTest("system Chrome unavailable for preview tests")
        # Use the real cache even though each child gets a disposable HOME.
        cache = Path(os.fsdecode(probe.stdout).strip())
        cls.cache = next(parent.parent for parent in cache.parents
                         if parent.name.startswith("chromium-"))
        cls.env["PLAYWRIGHT_BROWSERS_PATH"] = str(cls.cache)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Viewer)
        cls.addClassCleanup(cls.server.server_close)
        thread = Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def replay(self, steps, expected_code, *options, keep=False, missing_encoder=False):
        if not missing_encoder and any(o.startswith("--record") for o in options):
            if not any(self.cache.glob("ffmpeg-*/ffmpeg*")):
                self.skipTest("Playwright ffmpeg unavailable")
        with tempfile.TemporaryDirectory() as home:
            plan = Path(home) / "plan.json"
            plan.write_text(json.dumps({"steps": steps}))
            env = dict(self.env, HOME=home)
            if missing_encoder:
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(home) / "empty-cache")
            result = subprocess.run(
                [sys.executable, "-B", QA, "preview", "--port", str(self.server.server_port),
                 "--channel", "chrome", "--timeout", "2", "--plan", plan, *options],
                env=env, cwd=home, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, expected_code, result.stdout + result.stderr)
            reports = list(Path(home).rglob("preview-*/report.json"))
            self.assertEqual(len(reports), 1)
            raw = reports[0].read_text()
            folder = reports[0].parent
            expected_files = {"report.json"}
            if keep:
                expected_files.update({"recording.webm", "manifest.json"})
            self.assertEqual({p.name for p in folder.iterdir()}, expected_files)
            manifest_text = (folder / "manifest.json").read_text() if keep else ""
            for private in ("Pine Ridge", "No saved trails", "127.0.0.1", "Save trail"):
                self.assertNotIn(private, raw + manifest_text + result.stdout + result.stderr)
            data = json.loads(raw)
            self.assertEqual(data["kind"], "cloud-preview")
            self.assertEqual(data["mode"], "Full window")
            self.assertEqual(data["status"], ["PASS", "FAIL", "BLOCKED"][expected_code])
            if missing_encoder and expected_code == 2:
                self.assertIn("ffmpeg", data["reason"].lower())
            if keep:
                self.assertEqual(data["video"], "recording.webm")
                self.assertEqual(data["manifest"], "manifest.json")
                delay = int(options[options.index("--step-delay") + 1]) if "--step-delay" in options else 0
                self.assertEqual(data["step_delay_ms"], delay)
                video = (folder / data["video"]).read_bytes()
                self.assertTrue(video.startswith(bytes.fromhex("1a45dfa3")))
                manifest = json.loads(manifest_text)
                for field in ("mode", "status", "plan_digest", "video", "step_delay_ms"):
                    self.assertEqual(manifest[field], data[field])
                self.assertEqual(manifest["bytes"], len(video))
                self.assertEqual(manifest["sha256"], hashlib.sha256(video).hexdigest())
            else:
                self.assertNotIn("video", data)
                self.assertNotIn("manifest", data)
            return data["steps"]

    def test_record_and_discard_success(self):
        steps = [{"tap": "Save trail"}, {"expect": "Trail saved"}]
        self.replay(steps, 0, "--record", "--step-delay", "100", keep=True)
        self.replay(steps, 0, "--record-on-failure")

    def test_failure_recording_keeps_mismatch_and_interruption(self):
        self.replay([{"expect": "Trail saved"}], 1, "--record-on-failure", keep=True)
        self.replay([{"tap": "Reset"}, {"expect": "Pine Ridge"}],
                    2, "--record-on-failure", keep=True)

    def test_missing_encoder_blocks_only_requested_recording(self):
        steps = [{"expect": "No saved trails"}]
        self.replay(steps, 2, "--record", missing_encoder=True)
        self.replay(steps, 0, "--step-delay", "0", missing_encoder=True)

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

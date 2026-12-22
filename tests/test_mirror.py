import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import mirror
from mirror import Blocked, MIRROR, SETTINGS, Trial, WDA, validate

PROFILE = dict(bundle="org.example.qa19", build="19", icon="QA Probe",
               title="Squat", set="Set 2 / 3", button="70, kg, × 8 reps")


class Clock:
    now = 0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Screen:
    def __init__(self, clock=None):
        self.clock = clock or Clock()
        self.late = None
        self.opens = True
        self.icon_x = [120]
        self.app = SETTINGS
        self.stage = "icons"
        self.count = 8
        self.taps = []
        self.off = True
        self.close = True
        self.stale = False

    def later(self, seconds, **state):
        self.late = self.clock.now + seconds, state

    def active(self):
        if self.late and self.clock.now >= self.late[0]:
            vars(self).update(self.late[1])
            self.late = None
        return self.app

    def ready(self):
        assert self.app == SETTINGS

    def session(self, app, path):
        return dict(width=440, height=956)

    def tree(self, app=MIRROR):
        assert app == self.app
        root = ET.Element("Window")

        def add(kind, label, x, y, w=45, h=50, **attrs):
            ET.SubElement(root, "XCUIElementType" + kind, label=label, x=str(x), y=str(y),
                          width=str(w), height=str(h), visible="true", **attrs)

        if app == SETTINGS:
            add("Switch", "Apple Watch Mirroring", 340, 146, value="0" if self.off else "1")
        else:
            if self.close:
                add("Button", "Close", 386, 333)
            if self.stage == "icons":
                x = self.icon_x.pop(0) if len(self.icon_x) > 1 else self.icon_x[0]
                add("Icon", PROFILE["icon"], x, 500, 60, 60)
            elif self.stage == "card":
                add("StaticText", PROFILE["title"], 70, 500)
                add("StaticText", PROFILE["set"], 70, 560)
                add("Button", PROFILE["button"], 80, 640, 250)
            elif self.stage == "editor":
                add("Button", "Close", 80, 495, 60, 60)
                add("Other", "Reps", 63, 566, 300, 90)
                add("Other", "Weight", 63, 658)
                add("Button", "Finish set · 8 reps", 80, 760)
        return root

    def tap(self, x, y, app=MIRROR):
        assert app == self.app
        self.taps.append((x, y))
        if x == 365:
            self.off = not self.off
            if self.opens and not self.off:
                self.app = MIRROR
        elif x == 401:
            self.app, self.off = SETTINGS, True
        elif x == 150:
            self.stage = "editor" if self.stale else "card"
        elif x == 209:
            self.stage = "editor"
        elif x == 98:
            self.count -= 1
        elif x == 110:
            self.count, self.stage = 8, "card"
        else:
            raise AssertionError

    def matches(self, reps):
        return self.count == reps


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.reset()

    def reset(self, screen=Screen):
        self.clock = Clock()
        self.io = screen(self.clock)
        self.case = dict(visual=[], draft="none")
        self.trial = Trial(self.io, PROFILE, self.case)
        time = patch("mirror.time", self.clock)
        time.start()
        self.addCleanup(time.stop)

    def blocked(self, reason):
        with self.assertRaisesRegex(Blocked, reason):
            self.trial.run()

    def fail_launch(self):
        def launch():
            raise Blocked("launch_timeout")
        self.trial.launch = launch

    def test_stale_accessibility_value_and_cancel(self):
        validate(PROFILE)
        self.trial.run()
        self.assertEqual(self.case["visual"], [8, 7, 6])
        self.assertEqual(self.case["cancel_visual"], 8)
        self.assertEqual(self.case["draft"], "cancelled")
        self.assertTrue(self.case["restored"])
        self.assertEqual(self.io.count, 8)
        self.assertEqual(self.io.taps[-4:],
                         [(110, 523), (209, 665), (110, 523), (401, 348)])

    def test_cancel_is_checked_visually(self):
        class Kept(Screen):
            def tap(self, x, y, app=MIRROR):
                count = self.count
                super().tap(x, y, app)
                if x == 110:
                    self.count = count

        self.reset(Kept)
        self.blocked("cancel_not_confirmed")
        self.assertEqual(self.io.taps.count((110, 523)), 1)
        self.assertNotIn("cancel_visual", self.case)
        self.assertEqual(self.case["draft"], "unconfirmed")
        self.assertTrue(self.case["restored"])

    def test_reader_preflight_precedes_taps(self):
        def ready():
            raise Blocked("vision_unavailable")
        self.io.ready = ready
        self.blocked("vision_unavailable")
        self.assertEqual(self.io.taps, [])
        self.assertNotIn("restored", self.case)

    def test_reader_exit_codes(self):
        wda = WDA("unused", "a" * 36, "unused")
        wda.active = lambda: SETTINGS
        wda.request = lambda path: {"value": ""}
        for code in (0, 1):
            with patch("mirror.sp.run", return_value=SimpleNamespace(returncode=code)):
                wda.ready()
        for result in (dict(return_value=SimpleNamespace(returncode=3)),
                       dict(side_effect=OSError),
                       dict(side_effect=subprocess.TimeoutExpired("reader", 60))):
            with patch("mirror.sp.run", **result), \
                    self.assertRaisesRegex(Blocked, "vision_unavailable"):
                wda.ready()
        wda.active = lambda: MIRROR
        with self.assertRaisesRegex(Blocked, "surface_changed"):
            wda.ready()

    def test_icon_must_be_still(self):
        self.io.icon_x = [260, 200, 120]
        self.trial.run()
        self.assertEqual(self.io.taps[1], (150, 530))

    def test_unconfirmed_stale_draft(self):
        self.io.stale = True
        self.trial.p = dict(PROFILE, title="Other")
        self.blocked("card_unconfirmed")
        self.assertEqual(self.case["draft"], "unconfirmed")

    def test_recover_only_recognized_editor(self):
        self.io.stale = True
        self.trial.run()
        self.assertTrue(self.case["recovered"])
        self.assertEqual(self.io.taps.count((110, 523)), 3)
        self.assertEqual(self.case["draft"], "cancelled")

    def test_never_take_over_mirroring(self):
        self.io.off = False
        with self.assertRaisesRegex(Blocked, "switch_not_off"):
            self.trial.run()
        self.assertEqual(self.io.taps, [])

    def test_ocr_failure_never_repeats_tap(self):
        self.io.matches = lambda n: n == 8
        with self.assertRaisesRegex(Blocked, "visual_value"):
            self.trial.run()
        self.assertEqual(self.io.taps.count((98, 624)), 1)
        self.assertTrue(self.io.off)

    def test_missing_outer_close_does_not_tap_editor(self):
        self.io.close = False
        self.io.matches = lambda n: False
        self.blocked("visual_value_unconfirmed")
        self.assertEqual(self.case["restore_error"], "manual_restore_required")
        self.assertFalse(self.case["restored"])
        self.assertEqual(self.io.taps[-1], (209, 665))

    def test_unknown_icon_and_layout(self):
        self.trial.p = dict(PROFILE, icon="Test Other")
        with self.assertRaisesRegex(Blocked, "launch_timeout"):
            self.trial.run()
        self.assertEqual(self.io.taps, [(365, 162), (401, 348)])
        self.io.session = lambda *_: dict(width=375, height=800)
        with self.assertRaisesRegex(Blocked, "wrong_screen"):
            self.trial.run()
        self.assertEqual(len(self.io.taps), 2)

    def test_restore_turns_off_switch_without_overlay(self):
        self.io.opens = False
        self.blocked("launch_timeout")
        self.assertTrue(self.io.off and self.case["restored"])
        self.assertEqual(self.io.taps, [(365, 162)] * 2)

    def test_restore_taps_switch_once(self):
        self.io.opens = False
        self.fail_launch()
        tap = self.io.tap

        def stuck(*args):
            tap(*args)
            self.io.off = False
        self.io.tap = stuck
        self.blocked("launch_timeout")
        self.assertEqual(self.io.taps, [(365, 162)] * 2)
        self.assertFalse(self.case["restored"])

    def test_restore_waits_for_delayed_enable(self):
        self.fail_launch()

        def delayed(x, y, app=MIRROR):
            if x == 365:
                self.io.taps.append((x, y))
                self.io.later(3.5, app=MIRROR, off=False)
            else:
                Screen.tap(self.io, x, y, app)
        self.io.tap = delayed
        self.blocked("launch_timeout")
        self.assertEqual(self.io.taps, [(365, 162), (401, 348)])
        self.assertTrue(self.io.off and self.case["restored"])

    def test_restore_survives_transient_errors(self):
        for error in (OSError(), ValueError(), KeyError(), http.client.BadStatusLine(""),
                      ET.ParseError(), Blocked("wda_error"), Blocked("surface_changed"),
                      Blocked("locked")):
            with self.subTest(error=repr(error)):
                self.reset()
                self.fail_launch()
                active, errors = self.io.active, [error]

                def flaky():
                    if errors:
                        raise errors.pop()
                    return active()
                self.io.active = flaky
                self.blocked("launch_timeout")
                self.assertTrue(self.io.off and self.case["restored"])

    def test_restore_slow_close(self):
        def slow(x, y, app=MIRROR):
            if x == 401:
                self.io.taps.append((x, y))
                self.io.later(2.5, app=SETTINGS, off=True)
            else:
                Screen.tap(self.io, x, y, app)
        self.io.tap = slow
        self.trial.run()
        self.assertEqual(self.io.taps.count((401, 348)), 1)
        self.assertTrue(self.case["restored"])

    def test_restore_limits_close_taps(self):
        times = []

        def stuck(x, y, app=MIRROR):
            if x == 401:
                times.append(self.clock.now)
            else:
                Screen.tap(self.io, x, y, app)
        self.io.tap = stuck
        self.blocked("manual_restore_required")
        self.assertEqual(len(times), 2)
        self.assertGreaterEqual(times[1] - times[0], 3)
        self.assertFalse(self.case["restored"])

    def test_restore_never_taps_other_apps(self):
        def leave():
            self.io.app = "org.example.other"
            raise Blocked("unexpected_app")
        self.trial.launch = leave
        self.blocked("unexpected_app")
        self.assertEqual(self.io.taps, [(365, 162)])
        self.assertFalse(self.case["restored"])

    def test_restore_stops_when_session_changes(self):
        def changed(*_):
            raise Blocked("session_changed")

        def matches(reps):
            self.io.active = changed
            changed()
        self.io.matches = matches
        self.blocked("session_changed")
        self.assertEqual(self.io.taps[-1], (209, 665))
        self.assertEqual(self.case["restore_error"], "session_changed")
        self.assertFalse(self.case["restored"])
        self.assertLess(self.clock.now, 5)

    def test_wrong_session_and_locked_phone(self):
        wda = WDA("unused", "a" * 36, "unused")
        wda.request = lambda path: {"sessionId": "other"}
        with self.assertRaisesRegex(Blocked, "session_changed"):
            wda.tap(98, 624)
        wda.request = lambda path: {"sessionId": wda.sid, "value": True}
        with self.assertRaisesRegex(Blocked, "locked"):
            wda.tap(98, 624)

    def test_unsafe_profiles(self):
        for override in [dict(bundle="com.example.public"), dict(icon="Settings"),
                         dict(build=""), dict(x=99), dict(button="Finish")]:
            with self.assertRaises(Blocked):
                validate(dict(PROFILE, **override))


def run_main(screen, root):
    """Run main with every device and compiler call replaced."""
    profile = Path(root) / "profile.json"
    profile.write_text(json.dumps(PROFILE))
    argv = ["mirror.py", "--physical", "--allow-mirroring", "--phone", "phone",
            "--watch", "watch", "--profile", str(profile)]
    with patch.dict(os.environ, HOME=str(root)), patch.object(sys, "argv", argv), \
            patch("mirror.validate_devices"), patch("mirror.sp.run"), \
            patch("mirror.endpoint"), patch("mirror.time", screen.clock), \
            patch("mirror.WDA", lambda *_: screen):
        return mirror.main()


def read_report(root):
    path, = Path(root).glob("Developer/LocalArtifacts/parallel-mobile-testing/*/report.json")
    return json.loads(path.read_text())


def child(root, second):
    """Pause at each point where the parent sends a signal."""
    class Paused(Screen):
        def pause(self, name):
            print(name, flush=True)
            sys.stdin.readline()

        def matches(self, reps):
            self.pause("matching")
            return True

        def tap(self, x, y, app=MIRROR):
            if x == 401 and second:
                self.pause("restoring")
            super().tap(x, y, app)
            print("tap", x, flush=True)

    raise SystemExit(run_main(Paused(), root))


class MainTests(unittest.TestCase):
    def run_main(self, screen):
        with tempfile.TemporaryDirectory() as root, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = run_main(screen, root)
            return code, read_report(root)["cases"][0], out.getvalue()

    def test_pass_restores_handlers(self):
        before = [signal.getsignal(s) for s in mirror.SIGNALS]
        code, case, out = self.run_main(Screen())
        self.assertEqual((code, case["status"], case["draft"]), (0, "PASS", "cancelled"))
        self.assertNotIn("CHECK", out)
        self.assertEqual(before, [signal.getsignal(s) for s in mirror.SIGNALS])

    def test_failed_restore_is_not_a_pass(self):
        screen = Screen()
        tap = screen.tap
        screen.tap = lambda x, *args: None if x == 401 else tap(x, *args)
        code, case, out = self.run_main(screen)
        self.assertEqual((code, case["status"], case["reason"]),
                         (2, "BLOCKED", "manual_restore_required"))
        self.assertIn("CHECK MIRRORING", out)
        self.assertNotIn("CHECK WATCH EDIT", out)

    def test_original_reason_is_kept(self):
        screen = Screen()
        screen.close = False
        screen.matches = lambda reps: False
        code, case, out = self.run_main(screen)
        self.assertEqual((code, case["reason"], case["restore_error"]),
                         (2, "visual_value_unconfirmed", "manual_restore_required"))
        self.assertIn("CHECK MIRRORING", out)
        self.assertIn("CHECK WATCH EDIT", out)

    def test_signals_still_restore(self):
        paths = os.pathsep.join([str(Path(__file__).parent), str(Path(mirror.__file__).parent)])
        for first, second in ((signal.SIGTERM, None), (signal.SIGHUP, None),
                              (signal.SIGTERM, signal.SIGTERM)):
            with self.subTest(first=first, second=second), \
                    tempfile.TemporaryDirectory() as root:
                code = "import sys, test_mirror; test_mirror.child(sys.argv[1], sys.argv[2] == '1')"
                with subprocess.Popen(
                        [sys.executable, "-B", "-c", code, root, "1" if second else "0"],
                        env=dict(os.environ, PYTHONPATH=paths), text=True,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                    self.addCleanup(proc.kill)
                    for line in proc.stdout:
                        if line == "matching\n":
                            break
                    proc.send_signal(first)
                    if second:
                        self.assertEqual(proc.stdout.readline(), "restoring\n")
                        proc.send_signal(second)
                    out, _ = proc.communicate("\n" if second else None, timeout=20)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("tap 401", out)
                case = read_report(root)["cases"][0]
                self.assertEqual(case["reason"], "driver_interrupted")
                self.assertTrue(case["restored"])
                self.assertEqual(case["draft"], "unconfirmed")


class EndpointTests(unittest.TestCase):
    def test_phone_tunnel_only_and_exact_development_build(self):
        from mirror import endpoint

        devices = [dict(hardwareProperties=dict(udid=uid, reality="physical", deviceType=kind),
                        connectionProperties=dict(pairingState="paired"))
                   for uid, kind in (("phone", "iPhone"), ("watch", "appleWatch"))]
        app = dict(bundleIdentifier=PROFILE["bundle"], bundleVersion="19", builtByDeveloper=True)
        conn = dict(tunnelIPAddress="fd00::1")

        def command(argv, **kw):
            name = Path(argv[-1])
            data = dict(devices=dict(devices=devices), apps=dict(apps=[app]),
                        phone=dict(connectionProperties=conn))
            name.write_text(json.dumps(dict(result=data[name.name])))

        with tempfile.TemporaryDirectory() as tmp, patch("mirror.sp.run", command):
            def resolve():
                return endpoint("phone", "watch", PROFILE, Path(tmp))

            self.assertEqual(resolve(), "fd00::1")
            conn["tunnelIPAddress"] = "::1"
            with self.assertRaisesRegex(Blocked, "invalid_tunnel"):
                resolve()
            app["builtByDeveloper"] = False
            with self.assertRaisesRegex(Blocked, "wrong_build"):
                resolve()
            devices.pop()
            with self.assertRaisesRegex(Blocked, "destination_unknown"):
                resolve()

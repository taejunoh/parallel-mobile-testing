import base64
import json
import unittest
from unittest.mock import patch

from ios import IOS


UDID = "ABCD1234-5678-90AB-CDEF-1234567890AB"
SID = "11111111-2222-3333-4444-555555555555"
APP = "com.example.demo"
DEVICE = {"udid": UDID, "state": "Booted"}
STATUS = {"sessionId": None, "value": {"ready": True, "ios": {"simulatorVersion": "18"}}}
ACTIVE = {"value": {"bundleId": APP}}


class IOSTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enter_patch("ios._run")
        self.http = self.enter_patch("ios.http.client.HTTPConnection")
        self.conn = self.http.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.devices = [DEVICE]
        self.listener = b"123\n"
        self.env = f"WDA SIMULATOR_UDID={UDID} TOKEN=secret".encode()
        self.run.side_effect = lambda exe, *args: {
            "xcrun": json.dumps({"devices": {"com.apple.CoreSimulator.SimRuntime.iOS-18": self.devices}}),
            "/usr/sbin/lsof": self.listener,
            "/bin/ps": self.env,
        }[exe]

    def enter_patch(self, name):
        p = patch(name)
        self.addCleanup(p.stop)
        return p.start()

    def replies(self, *items):
        self.response.read.side_effect = [json.dumps(x) for x in items]

    def test_requires_booted_specific_simulator(self):
        self.devices = [dict(DEVICE, state="Shutdown"), dict(DEVICE, udid=SID)]
        for value in (UDID, "booted"):
            with self.assertRaises(RuntimeError):
                IOS(value, APP, 8100)
        self.http.assert_not_called()

    def test_requires_unique_verified_listener(self):
        for value in (b"", self.env.replace(b"SIMULATOR_", b"OTHER_SIMULATOR_"),
                      self.env.replace(UDID.encode(), SID.encode()), self.env + b" " + self.env):
            self.env = value
            with self.assertRaises(RuntimeError) as err:
                IOS(UDID, APP, 8100)
            self.assertNotIn("secret", str(err.exception))
        self.listener = b"123\n456\n"
        with self.assertRaisesRegex(RuntimeError, "one local"):
            IOS(UDID, APP, 8100)
        self.http.assert_not_called()

    def test_changed_listener_and_redirect(self):
        driver = IOS(UDID, APP, 8100)
        self.listener = b"456\n"
        with self.assertRaisesRegex(RuntimeError, "listener changed"):
            driver.launch()
        self.conn.request.assert_not_called()
        self.listener = b"123\n"
        self.response.status = 302
        with self.assertRaisesRegex(RuntimeError, "302"):
            driver.launch()
        self.http.assert_called_with("127.0.0.1", 8100, timeout=45)
        self.conn.request.assert_called_once()

    def test_does_not_replace_existing_session(self):
        driver = IOS(UDID, APP, 8100)
        self.replies(dict(STATUS, sessionId=SID))
        with self.assertRaises(RuntimeError):
            driver.launch()
        driver.close()
        self.conn.request.assert_called_once()

    def test_foreground_loss_and_launch_cleanup(self):
        driver = IOS(UDID, APP, 8100)
        other = {"value": {"bundleId": "com.apple.springboard"}}
        self.replies(STATUS, {"sessionId": SID, "value": {}}, other, {"value": None})
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            driver.launch()
        self.assertEqual(self.conn.request.call_args.args[:2], ("DELETE", "/session/" + SID))
        driver.session = SID
        self.replies(other, other)
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            driver.snapshot()
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            driver.tap(1, 2)
        self.assertEqual(self.conn.request.call_args.args[0], "GET")

    def test_session_snapshot_tap_close(self):
        driver = IOS(UDID, APP, 8100)
        button = {"type": "Button", "isVisible": "1", "rawIdentifier": "save",
                  "label": "Save", "rect": {"x": 10, "y": 20, "width": 45, "height": 30}}
        tree = {"type": "Application", "children": [
            button, dict(button, isVisible="0"),
            dict(button, type="SecureTextField", children=[button]),
        ]}
        png = b"\x89PNG\r\n\x1a\n"
        ok = {"value": None}
        self.replies(STATUS, {"sessionId": SID, "value": {}}, ACTIVE, ok,
                     ACTIVE, {"value": tree}, ACTIVE, {"value": base64.b64encode(png).decode()},
                     ACTIVE, ACTIVE, ok, ok)
        driver.launch()
        self.assertEqual(driver.snapshot(), (png, [{"label": "Save", "id": "save", "x": 32, "y": 35}]))
        driver.tap(32, 35)
        driver.close()
        driver.close()
        calls = self.conn.request.call_args_list
        self.assertEqual(json.loads(calls[1].args[2])["capabilities"]["alwaysMatch"],
                         {"bundleId": APP, "forceAppLaunch": False, "shouldTerminateApp": False})
        self.assertEqual(calls[-2].args[:2], ("POST", f"/session/{SID}/wda/tap"))
        self.assertEqual(json.loads(calls[-2].args[2]), {"x": 32, "y": 35})
        self.assertEqual(calls[-1].args[:2], ("DELETE", "/session/" + SID))

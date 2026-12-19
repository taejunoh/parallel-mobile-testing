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
        self.replies(STATUS, {"sessionId": SID, "value": {}}, other, dict(STATUS, sessionId=SID), {"value": None})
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

    def test_close_never_deletes_missing_or_replaced_session(self):
        for status in (STATUS, {"value": {}}, dict(STATUS, sessionId=UDID)):
            with self.subTest(status=status):
                driver = IOS(UDID, APP, 8100)
                driver.session = SID
                self.conn.request.reset_mock()
                self.replies(status)
                with self.assertRaisesRegex(RuntimeError, "ownership"):
                    driver.close()
                driver.close()
                self.conn.request.assert_called_once()
                self.assertEqual(self.conn.request.call_args.args[:2], ("GET", "/status"))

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
                     ACTIVE, ACTIVE, ok, dict(STATUS, sessionId=SID), ok)
        driver.launch()
        self.assertEqual(driver.snapshot(), (png, [{"label": "Save", "id": "save", "x": 32, "y": 35}]))
        driver.tap(32, 35)
        driver.close()
        driver.close()
        calls = self.conn.request.call_args_list
        self.assertEqual(json.loads(calls[1].args[2])["capabilities"]["alwaysMatch"],
                         {"bundleId": APP, "forceAppLaunch": False, "shouldTerminateApp": False})
        self.assertEqual(calls[-3].args[:2], ("POST", f"/session/{SID}/wda/tap"))
        self.assertEqual(json.loads(calls[-3].args[2]), {"x": 32, "y": 35})
        self.assertEqual(calls[-1].args[:2], ("DELETE", "/session/" + SID))

    def test_scroll_uses_window_points_and_content_direction(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        for direction, start, end in (("down", 600, 200), ("up", 200, 600)):
            self.replies(ACTIVE, {"value": {"width": 390, "height": 800}}, ACTIVE, {"value": None})
            driver.scroll(direction)
            calls = self.conn.request.call_args_list
            self.assertEqual(calls[-3].args[:2], ("GET", f"/session/{SID}/window/size"))
            self.assertEqual(calls[-1].args[:2], ("POST", f"/session/{SID}/wda/dragfromtoforduration"))
            self.assertEqual(json.loads(calls[-1].args[2]), {
                "fromX": 195, "fromY": start, "toX": 195, "toY": end, "duration": 0.1,
            })
        with self.assertRaises(RuntimeError):
            driver.scroll("left")
        self.replies(ACTIVE, {"value": {"width": 0, "height": 100}})
        with self.assertRaisesRegex(RuntimeError, "window size"):
            driver.scroll("up")
        self.replies(ACTIVE, {"value": {"width": 390, "height": 800}}, {"value": {}})
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            driver.scroll("down")
        self.assertEqual(self.conn.request.call_args.args[0], "GET")

    def input_node(self, **overrides):
        return dict({"type": "TextField", "label": "이름 '1'", "rawIdentifier": "name",
                     "isVisible": "1", "isEnabled": "1", "value": "old",
                     "rect": {"x": 10, "y": 20, "width": 120, "height": 44}}, **overrides)

    def test_replace_text_by_exact_selector(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        element = {"element-6066-11e4-a52e-4f735466cecf": UDID}
        ok = {"value": None}
        for field, selector, attr, kind in (("id", "name", "name", "TextField"),
                                             ("label", "이름 '1'", "label", "SearchField")):
            node = self.input_node(type=kind)
            self.replies(ACTIVE, {"value": node}, {"value": [element]}, {"value": selector},
                         ACTIVE, ok, ACTIVE, ok)
            driver.enter_text(field, selector, "서울 ☕️")
            calls = self.conn.request.call_args_list
            path = f"/session/{SID}/element/{UDID}"
            query = json.loads(calls[-6].args[2])
            self.assertEqual(query["using"], "xpath")
            self.assertIn("XCUIElementType" + kind, query["value"])
            self.assertNotIn(selector, query["value"])
            self.assertEqual(calls[-5].args[:2], ("GET", path + "/attribute/" + attr))
            self.assertEqual(calls[-3].args[:2], ("POST", path + "/clear"))
            self.assertEqual(calls[-1].args[:2], ("POST", path + "/value"))
            self.assertEqual(json.loads(calls[-1].args[2]), {"text": "서울 ☕️"})

    def test_input_rejects_unsafe_targets_and_control_keys(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        node = self.input_node()
        for children in ([node, node], [dict(node, isEnabled="0")], [dict(node, isVisible="0")],
                         [dict(node, type="SecureTextField", children=[node])],
                         [dict(node, type="Button")], [dict(node, rawIdentifier=None, label="name")]):
            self.replies(ACTIVE, {"value": {"type": "Application", "children": children}})
            with self.assertRaises(RuntimeError) as error:
                driver.enter_text("id", "name", "secret")
            self.assertNotIn("secret", str(error.exception))
        for text in ("secret\r", "secret\n", "secret\t", "secret\b"):
            with self.assertRaises(RuntimeError):
                driver.enter_text("id", "name", text)
        self.assertTrue(all(c.args[0] == "GET" for c in self.conn.request.call_args_list))

    def test_input_stops_if_target_changes_or_foreground_lost_after_clear(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        element = {"element-6066-11e4-a52e-4f735466cecf": UDID}
        prefix = (ACTIVE, {"value": self.input_node()}, {"value": [element]})
        self.replies(*prefix, {"value": "other"})
        with self.assertRaisesRegex(RuntimeError, "changed"):
            driver.enter_text("id", "name", "secret")
        self.replies(*prefix, {"value": "name"}, ACTIVE, {"value": None}, {"value": {}})
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            driver.enter_text("id", "name", "secret")
        self.assertFalse(any(c.args[1].endswith("/value") for c in self.conn.request.call_args_list))

    def test_input_snapshot_exposes_value_only_on_nonsecure_fields(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        tree = {"type": "Application", "children": [
            self.input_node(), self.input_node(type="SecureTextField", value="secret"),
            self.input_node(type="Button", value="ignored"),
        ]}
        self.replies(ACTIVE, {"value": tree}, ACTIVE,
                     {"value": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()}, ACTIVE)
        _, nodes = driver.snapshot()
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0]["value"], "old")
        self.assertNotIn("value", nodes[1])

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

    def test_launch_error_survives_failed_cleanup(self):
        driver = IOS(UDID, APP, 8100)
        self.replies(STATUS, {"sessionId": SID, "value": {}},
                     {"value": {"bundleId": "org.other"}}, STATUS)
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            driver.launch()
        self.assertIn("ownership", str(driver.cleanup_error))
        driver.close()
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
        self.assertEqual(driver.snapshot(), (png, [{"label": "Save", "id": "save", "x": 32, "y": 35,
                                                  "type": "Button", "rect": button["rect"]}]))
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

    def tap_fixture(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        button = self.input_node(type="Button", isSelected="0")
        self.replies(ACTIVE, {"value": button}, ACTIVE)
        node, = driver.visible_nodes()
        self.assertIs(node["enabled"], True)
        self.assertIs(node["selected"], False)
        element = {"element-6066-11e4-a52e-4f735466cecf": UDID}
        self.conn.request.reset_mock()
        return driver, button, node, element

    def test_tap_native_element_by_id_or_label(self):
        driver, button, node, element = self.tap_fixture()
        for field in ("id", "label"):
            self.replies(ACTIVE, {"value": button}, {"value": [element]},
                         {"value": node["id"]}, {"value": node["label"]}, {"value": button}, ACTIVE, {"value": None})
            driver.tap_selector({field: node[field]}, node)
            calls = self.conn.request.call_args_list
            query = json.loads(calls[-6].args[2])["value"]
            self.assertIn("XCUIElementTypeButton", query)
            self.assertIn("@enabled='true'", query)
            self.assertNotIn(node[field], query)
            self.assertEqual(calls[-1].args[:2], ("POST", f"/session/{SID}/element/{UDID}/click"))

    def test_tap_stops_on_changed_target_or_ambiguous_binding(self):
        driver, button, node, element = self.tap_fixture()
        for fresh in (dict(button, isVisible="0"), dict(button, isEnabled="0"),
                      dict(button, label="Other"), dict(button, type="Cell"),
                      dict(button, type="Button | //*"), dict(button, rawIdentifier=None, label="name"),
                      dict(button, rect=dict(button["rect"], x=11)),
                      {"type": "Application", "children": [button, button]}):
            self.replies(ACTIVE, {"value": fresh})
            with self.assertRaises(RuntimeError):
                driver.tap_selector({"id": "name"}, node)
        for matches in ([], [element, element], [{next(iter(element)): "../click"}]):
            self.replies(ACTIVE, {"value": button}, {"value": matches})
            with self.assertRaises(RuntimeError):
                driver.tap_selector({"id": "name"}, node)
        for name, app in (("other", ACTIVE), ("name", {"value": {}})):
            self.replies(ACTIVE, {"value": button}, {"value": [element]}, {"value": name},
                         {"value": node["label"]}, {"value": button}, app)
            with self.assertRaises(RuntimeError):
                driver.tap_selector({"id": "name"}, node)
        self.assertFalse(any(c.args[1].endswith(("/click", "/tap")) for c in self.conn.request.call_args_list))

    def test_same_frame_different_identity_blocks_native_commands(self):
        driver, button, node, element = self.tap_fixture()
        for command in (driver.tap_selector, driver.is_selected):
            for name, label in (("other", node["label"]), ("name", "other")):
                self.replies(ACTIVE, {"value": button}, {"value": [element]},
                             {"value": name}, {"value": label}, {"value": button}, ACTIVE, {"value": True})
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    command({"label": node["label"]}, node)
        self.assertFalse(any(c.args[1].endswith(("/click", "/selected"))
                             for c in self.conn.request.call_args_list))

    def test_name_fallback_cannot_hide_replaced_raw_identifier_after_binding(self):
        driver, button, _, element = self.tap_fixture()
        original = dict(button, rawIdentifier="Shared", label="Shared")
        replacement = dict(original, rawIdentifier=None)
        self.replies(ACTIVE, {"value": original}, ACTIVE)
        node, = driver.visible_nodes()
        for command in (driver.tap_selector, driver.is_selected):
            for field in ("id", "label"):
                self.replies(ACTIVE, {"value": original}, {"value": [element]},
                             {"value": "Shared"}, {"value": "Shared"},
                             {"value": replacement}, ACTIVE, {"value": True})
                with self.assertRaisesRegex(RuntimeError, "eligible|changed"):
                    command({field: "Shared"}, node)
        self.assertFalse(any(c.args[1].endswith(("/click", "/selected"))
                             for c in self.conn.request.call_args_list))

    def test_binding_accepts_missing_label_or_missing_identifier(self):
        driver, button, node, element = self.tap_fixture()
        for button, selector, name, label in (
                (dict(button, label=None), {"id": "name"}, "name", None),
                (dict(button, rawIdentifier=None), {"label": node["label"]}, node["label"], node["label"])):
            self.replies(ACTIVE, {"value": button}, ACTIVE, ACTIVE, {"value": button},
                         {"value": [element]}, {"value": name}, {"value": label}, {"value": button}, ACTIVE, {"value": None})
            driver.tap_selector(selector, driver.visible_nodes()[0])
            self.assertTrue(self.conn.request.call_args.args[1].endswith("/click"))

    def test_observed_input_checks_identity_and_value_before_clear(self):
        driver, _, _, element = self.tap_fixture()
        field = self.input_node()
        self.replies(ACTIVE, {"value": field}, ACTIVE)
        node, = driver.visible_nodes()
        for changed in (dict(field, value="updated"), dict(field, label="other"),
                        dict(field, rect=dict(field["rect"], x=20))):
            self.replies(ACTIVE, {"value": changed})
            with self.assertRaisesRegex(RuntimeError, "changed"):
                driver.enter_text("id", "name", "sample", observed=node)
        prefix = (ACTIVE, {"value": field}, {"value": [element]},
                  {"value": "name"}, {"value": node["label"]})
        self.replies(*prefix, {"value": "updated"})
        with self.assertRaisesRegex(RuntimeError, "changed"):
            driver.enter_text("id", "name", "sample", observed=node)
        self.assertFalse(any(c.args[1].endswith("/clear") for c in self.conn.request.call_args_list))
        self.replies(*prefix, {"value": "old"}, {"value": field}, ACTIVE, {"value": None}, ACTIVE, {"value": None})
        driver.enter_text("id", "name", "sample", observed=node)
        self.assertEqual(self.conn.request.call_args.args[:2], ("POST", f"/session/{SID}/element/{UDID}/value"))

    def test_uncertain_click_never_retries_or_sends_coordinates(self):
        driver, button, node, element = self.tap_fixture()
        self.replies(ACTIVE, {"value": button}, {"value": [element]}, {"value": "name"},
                     {"value": node["label"]}, {"value": button}, ACTIVE)
        self.response.read.side_effect = [*self.response.read.side_effect, TimeoutError()]
        with self.assertRaisesRegex(RuntimeError, "communication"):
            driver.tap_selector({"id": "name"}, node)
        self.assertEqual([c.args[1].split("/")[-1] for c in self.conn.request.call_args_list
                          if c.args[0] == "POST"], ["elements", "click"])

    def test_selected_uses_wda_element_state_without_guessing_from_value(self):
        driver, button, node, element = self.tap_fixture()
        button.pop("isSelected")
        button["isEnabled"] = "0"
        self.replies(ACTIVE, {"value": button}, ACTIVE)
        node, = driver.visible_nodes()
        self.assertIs(node["enabled"], False)
        self.assertNotIn("selected", node)
        for state in (True, False, None):
            self.replies(ACTIVE, {"value": button}, {"value": [element]},
                         {"value": "name"}, {"value": node["label"]}, {"value": button}, ACTIVE, {"value": state})
            if state is None:
                with self.assertRaises(RuntimeError):
                    driver.is_selected({"id": "name"}, node)
            else:
                self.assertIs(driver.is_selected({"id": "name"}, node), state)
            self.assertEqual(self.conn.request.call_args.args[:2], ("GET", f"/session/{SID}/element/{UDID}/selected"))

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

    def test_search_icon_does_not_match_as_an_editable_field(self):
        driver = IOS(UDID, APP, 8100)
        driver.session = SID
        field = self.input_node(type="SearchField", label="Search", rawIdentifier=None)
        tree = {"type": "Application", "children": [field, dict(field, type="Image")]}
        element = {"element-6066-11e4-a52e-4f735466cecf": UDID}
        ok = {"value": None}
        self.replies(ACTIVE, {"value": tree}, {"value": [element]}, {"value": "Search"},
                     ACTIVE, ok, ACTIVE, ok)
        driver.enter_text("label", "Search", "Sample")
        self.assertEqual(self.conn.request.call_args.args[1], f"/session/{SID}/element/{UDID}/value")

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


class SharedWDATests(unittest.TestCase):
    PHONE = "00000000-1234567890ABCDEF"
    PREFIX = "/private/token"
    URL = "http://127.0.0.1:56789" + PREFIX
    IDLE = {"sessionId": None, "value": {"ready": True}}

    def setUp(self):
        import os
        from pathlib import Path
        import tempfile
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        broker = home / ".local/bin/wda-shared"
        broker.parent.mkdir(parents=True)
        broker.touch(mode=0o700)
        broker.with_name("device").write_text(self.PHONE)
        self.lease = broker.with_name("exclusive").open("a")
        self.addCleanup(self.lease.close)
        self.state = broker.with_name("state")
        self.state.write_text(json.dumps({"pid": 123, "url": self.URL}))
        for p in (patch("ios.Path.home", return_value=home),
                  patch.dict(os.environ, WDA_URL=self.URL),
                  patch("ios.shutil.which", return_value="idevice_id")):
            p.start()
            self.addCleanup(p.stop)
        self.run = IOSTests.enter_patch(self, "ios._run")
        self.usb = self.PHONE.encode() + b"\n"
        self.run.side_effect = lambda exe, *args: {
            "idevice_id": self.usb, "/usr/sbin/lsof": b"123\n",
        }[exe]
        self.http = IOSTests.enter_patch(self, "ios.http.client.HTTPConnection")
        self.conn = self.http.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200

    def driver(self):
        return IOS(self.PHONE, APP, 8100, shared=True)

    def test_env_alone_cannot_bypass_broker(self):
        self.lease.close()
        with self.assertRaisesRegex(RuntimeError, "lease"):
            self.driver()
        self.http.assert_not_called()

    def test_preflight_only_checks_idle_and_preserves_prefix(self):
        driver = self.driver()
        IOSTests.replies(self, self.IDLE)
        driver.check_connection()
        driver.close()
        self.http.assert_called_once_with("127.0.0.1", 56789, timeout=45)
        self.conn.request.assert_called_once()
        self.assertEqual(self.conn.request.call_args.args[:2], ("GET", self.PREFIX + "/status"))

    def test_prefix_on_session_commands_and_owned_cleanup(self):
        driver = self.driver()
        ok = {"value": None}
        IOSTests.replies(self, self.IDLE, dict(ok, sessionId=SID), ACTIVE, ok,
                         dict(self.IDLE, sessionId=SID), ok)
        driver.launch()
        driver.close()
        for call in self.conn.request.call_args_list:
            self.assertTrue(call.args[1].startswith(self.PREFIX + "/"))
        self.assertEqual(self.conn.request.call_args.args[:2],
                         ("DELETE", self.PREFIX + "/session/" + SID))

    def test_wrong_phone_missing_usb_and_mismatched_broker(self):
        from ios import shared_runner
        for target in (UDID, self.PHONE[:-1] + "1", None):
            with self.assertRaises(RuntimeError):
                shared_runner(target)
        self.run.assert_not_called()
        self.usb = b""
        with self.assertRaisesRegex(RuntimeError, "USB"):
            self.driver()
        self.usb = self.PHONE.encode()
        for state in ({"pid": 321, "url": self.URL}, {"pid": 123, "url": self.URL + "x"}, {}):
            self.state.write_text(json.dumps(state))
            with self.assertRaises(RuntimeError):
                self.driver()
        self.http.assert_not_called()

    def test_rejects_invalid_or_remote_endpoints_without_disclosure(self):
        import os
        for url in ("", self.URL.replace("127.0.0.1", "192.0.2.1"),
                    self.URL + "?secret", self.URL + "/../status",
                    self.URL.replace(self.PREFIX, ""), self.URL.replace("56789", "70000")):
            self.state.write_text(json.dumps({"pid": 123, "url": url}))
            with patch.dict(os.environ, WDA_URL=url), self.assertRaises(RuntimeError) as exc:
                self.driver()
            self.assertNotIn(self.PREFIX, str(exc.exception))
        self.http.assert_not_called()

    def test_busy_missing_session_id_or_redirect_never_creates_session(self):
        driver = self.driver()
        IOSTests.replies(self, dict(self.IDLE, sessionId=SID), {"value": {"ready": True}})
        for code in (200, 200, 302):
            self.response.status = code
            with self.assertRaises(RuntimeError):
                driver.launch()
            driver.close()
        self.assertEqual([c.args[0] for c in self.conn.request.call_args_list], ["GET"] * 3)

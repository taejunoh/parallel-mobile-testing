import unittest
from unittest.mock import patch

from android import Android


class AndroidTests(unittest.TestCase):
    @patch.object(Android, "_adb")
    def test_rejects_unverified_device(self, adb):
        with self.assertRaises(RuntimeError):
            Android("physical", "com.example")
        adb.assert_not_called()
        adb.side_effect = [b"device", b"0", b""]
        with self.assertRaises(RuntimeError):
            Android("emulator-5554", "com.example")

    @patch.object(Android, "_adb")
    def test_snapshot_and_focus_guard(self, adb):
        focus = b"mCurrentFocus=Window{abc u0 com.example/.Main}"
        png = b"\x89PNG\r\n\x1a\n"
        xml = b"""<hierarchy>
        <node package="com.example" bounds="[1,2][5,8]" text="OK" resource-id="button"/>
        <node package="com.example" bounds="[1,2][5,8]" password="true" text="secret"/>
        </hierarchy>"""
        adb.side_effect = [b"device", b"1", focus, b"", xml, b"", focus, png, focus,
                           b"mCurrentFocus=Window{abc u0 com.other/.Main}"]
        driver = Android("emulator-5554", "com.example")
        self.assertEqual(driver.snapshot(), (png, [{"label": "OK", "id": "button", "x": 3, "y": 5}]))
        self.assertEqual(adb.call_args_list[3].args[-1], adb.call_args_list[5].args[-1])
        with self.assertRaises(RuntimeError):
            driver.tap(3, 5)


class AndroidActionTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(Android, "_adb")
        self.adb = patcher.start()
        self.addCleanup(patcher.stop)
        self.focus = b"mCurrentFocus=Window{abc u0 com.example/.Main}"
        self.adb.side_effect = [b"device", b"1"]
        self.driver = Android("emulator-5554", "com.example")
        self.adb.reset_mock()
        self.dumps = []
        self.adb.side_effect = self.reply

    def reply(self, *args):
        if args[:2] == ("shell", "dumpsys"):
            return self.focus
        if args[:2] == ("exec-out", "screencap"):
            return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (800).to_bytes(4, "big") + (400).to_bytes(4, "big")
        if args[:2] == ("exec-out", "cat"):
            return ("<hierarchy>" + self.dumps.pop(0) + "</hierarchy>").encode()
        return b""

    def test_unready_emulator_blocks_launch(self):
        self.adb.return_value = b"0"
        self.adb.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "booting"):
            self.driver.launch()
        self.adb.assert_called_once_with("shell", "getprop", "sys.boot_completed")

    def inputs(self):
        return [c.args[2:] for c in self.adb.call_args_list if c.args[:2] == ("shell", "input")]

    def edit(self, **changes):
        attrs = {"package": "com.example", "class": "android.widget.EditText",
                 "enabled": "true", "password": "false", "text": "", "focused": "false",
                 "resource-id": "query", "content-desc": "Search", "bounds": "[0,0][80,40]"}
        attrs.update(changes)
        return "<node " + " ".join(f'{k}="{v}"' for k, v in attrs.items()) + "/>"

    def test_scroll(self):
        self.driver.scroll("down")
        self.driver.scroll("up")
        with self.assertRaises(RuntimeError):
            self.driver.scroll("left")
        self.assertEqual(self.inputs(), [
            ("swipe", "400", "300", "400", "100", "350"),
            ("swipe", "400", "100", "400", "300", "350")])

    def test_input(self):
        self.dumps = [self.edit(), self.edit(focused="true")]
        self.driver.enter_text("label", "Search", "A b9")
        self.assertEqual(self.inputs(), [("tap", "40", "20"), ("text", "A%sb9")])

    def test_reject_unsafe_text_before_interaction(self):
        for text in ("", "한글", "%s", "a;b", "a\n", "$HOME", None):
            with self.assertRaises(RuntimeError):
                self.driver.enter_text("id", "query", text)
        self.adb.assert_not_called()

    def test_unsafe_target(self):
        for xml in ("", self.edit() * 2, self.edit(password="true"), self.edit(enabled="false"),
                    self.edit(text="existing"), self.edit(**{"class": "android.widget.Button"}),
                    self.edit(**{"visible-to-user": "false"}), self.edit(bounds="[900,0][950,10]")):
            self.dumps = [xml]
            with self.assertRaises(RuntimeError):
                self.driver.enter_text("id", "query", "foo")
        self.assertEqual(self.inputs(), [])

    def test_failed_focus(self):
        self.dumps = [self.edit(), self.edit()]
        with self.assertRaises(RuntimeError):
            self.driver.enter_text("id", "query", "foo")
        self.assertEqual(self.inputs(), [("tap", "40", "20")])

    def test_foreground_guard(self):
        self.focus = b"mCurrentFocus=Window{abc u0 other.app/.Main}"
        with self.assertRaises(RuntimeError):
            self.driver.scroll("down")
        with self.assertRaises(RuntimeError):
            self.driver.enter_text("id", "query", "foo")
        self.assertEqual(self.inputs(), [])

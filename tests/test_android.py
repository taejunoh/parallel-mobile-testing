import unittest
from unittest.mock import patch

from android import Android


class AndroidTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    @patch("android.subprocess.run")
    @patch("android.socket.create_connection", side_effect=ConnectionRefusedError())
    def test_missing_server_never_invokes_adb(self, connect, run):
        with self.assertRaisesRegex(RuntimeError, "existing local"):
            Android("emulator-5554", "com.example")
        run.assert_not_called()

    @patch.dict("os.environ", {"ADB_SERVER_SOCKET":"tcp:remote:5037"}, clear=True)
    @patch("android.subprocess.run")
    @patch("android.socket.create_connection")
    def test_remote_server_blocked(self, connect, run):
        with self.assertRaisesRegex(RuntimeError, "local TCP"):
            Android("emulator-5554", "com.example")
        connect.assert_not_called()
        run.assert_not_called()

    @patch.dict("os.environ", {"ADB_SERVER_SOCKET":"tcp:localhost:5040"}, clear=True)
    @patch("android.subprocess.run")
    @patch("android.socket.create_connection")
    def test_version_mismatch_blocks_device_command(self, connect, run):
        conn = connect.return_value.__enter__.return_value
        stream = conn.makefile.return_value.__enter__.return_value
        stream.read.return_value = b"OKAY00040028"
        run.return_value.stdout = b"Android Debug Bridge version 1.0.41"
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            Android("emulator-5554", "com.example")
        connect.assert_called_once_with(("127.0.0.1", 5040), timeout=2)
        conn.sendall.assert_called_once_with(b"000chost:version")
        self.assertEqual([call.args[0] for call in run.call_args_list], [["adb", "version"]])

    @patch.dict("os.environ", {"ANDROID_ADB_SERVER_PORT":"5040"}, clear=True)
    @patch("android.subprocess.run")
    @patch("android.socket.create_connection")
    def test_ready_custom_port_is_checked_before_each_command(self, connect, run):
        conn = connect.return_value.__enter__.return_value
        conn.makefile.return_value.__enter__.return_value.read.return_value = b"OKAY00040029"
        from subprocess import CompletedProcess
        run.side_effect = [CompletedProcess([], 0, value) for value in
                           (b"Android Debug Bridge version 1.0.41", b"device", b"1")]
        Android("emulator-5554", "com.example")
        self.assertEqual(connect.call_count, 2)
        self.assertEqual(run.call_args_list[1].args[0], [
            "adb", "-H", "127.0.0.1", "-P", "5040", "-s", "emulator-5554", "get-state"])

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

    def test_known_boolean_states_and_unknowns(self):
        self.dumps = [self.edit(enabled="false", selected="true") +
                      self.edit(enabled="unknown", checked="true")]
        known, unknown = self.driver.visible_nodes()
        self.assertIs(known["enabled"], False)
        self.assertIs(known["selected"], True)
        self.assertNotIn("enabled", unknown)
        self.assertNotIn("selected", unknown)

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

    def test_moved_input_reference_stops_before_focus(self):
        self.dumps = [self.edit(), self.edit(bounds="[20,0][100,40]")]
        observed, = self.driver.visible_nodes()
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.driver.enter_text("id", "query", "sample", observed=observed)
        self.assertEqual(self.inputs(), [])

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


class USBDeviceTests(unittest.TestCase):
    row = b"PIXEL123 device usb:1-3 product:example transport_id:42\n"

    @patch.object(Android, "_adb")
    def test_explicit_consent_and_local_serial(self, adb):
        for serial in ("emulator-5554", "127.0.0.1:5555", "adb-Pixel-xyz", "", "-s", None):
            with self.assertRaises(RuntimeError):
                Android(serial, "com.example", physical=True)
        for mode in (False, "true", 1):
            with self.assertRaises(RuntimeError):
                Android("PIXEL123", "com.example", physical=mode)
        adb.assert_not_called()

    @patch.object(Android, "_adb")
    def test_refuse_missing_or_ambiguous_usb_before_shell(self, adb):
        for listing in (b"", self.row * 2, self.row.replace(b"device", b"unauthorized"),
                        self.row.replace(b"device", b"offline"), self.row.replace(b"usb:1-3", b""),
                        self.row.replace(b"PIXEL123", b"PIXEL1234"), self.row.replace(b"42", b"-1")):
            adb.reset_mock()
            adb.return_value = listing
            with self.assertRaises(RuntimeError):
                Android("PIXEL123", "com.example", physical=True)
            adb.assert_called_once_with("devices", "-l")

    @patch.object(Android, "_adb")
    def test_emulator_flag_on_usb(self, adb):
        adb.side_effect = [self.row, b"device", b"", b"1"]
        with self.assertRaisesRegex(RuntimeError, "emulator flag"):
            Android("PIXEL123", "com.example", physical=True)

    @patch.object(Android, "_ready_port", return_value="5037")
    @patch("android.subprocess.run")
    def test_usb_pins_authorized_transport(self, run, ready):
        from subprocess import CompletedProcess
        run.side_effect = [CompletedProcess([], 0, value) for value in
                           (b"List of devices attached\n" + self.row, b"device", b"", b"0")]
        Android("PIXEL123", "com.example", physical=True)
        self.assertEqual(ready.call_count, 4)
        self.assertEqual(run.call_args_list[0].args[0][5:], ["devices", "-l"])
        for command in run.call_args_list[1:]:
            self.assertEqual(command.args[0][5:7], ["-t", "42"])

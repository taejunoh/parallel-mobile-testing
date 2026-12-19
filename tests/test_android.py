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

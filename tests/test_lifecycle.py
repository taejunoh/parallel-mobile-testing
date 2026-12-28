"""No live devices or driver processes are used."""
import json
import unittest
from unittest.mock import patch

from lifecycle import managed, _sim_state, _owns, _Server


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.ios = dict(manage_virtual=True, device="00000000-0000-0000-0000-000000000001",
                        platform="ios", app="org.example", port=8100)
        self.android = dict(manage_virtual=True, device="emulator-5554", platform="android",
                            app="org.example", avd="Demo")
        self.report = {"run_id": "demo", "cleanup_status": "NOT_NEEDED"}
        for name in ("_run", "_Server", "_launch", "Android", "IOS"):
            patcher = patch("lifecycle." + name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.server = self._Server.return_value
        self.server.name.return_value = "Demo"
        self.server._adb.return_value = b"1"
        self.child = self._launch.return_value
        self.child.poll.return_value = None
        self.child.pid = 321
        self._run.return_value = b"321\n"

    @patch("android.subprocess.run")
    @patch.object(_Server, "_ready_port", return_value="5037")
    def test_guarded_server_before_android_init(self, guard, run):
        run.return_value.stdout = b"List of devices attached\nemulator-5554 device info\n"
        server = _Server()
        self.assertEqual(server.emulators(), {"emulator-5554": "device"})
        guard.assert_called_once_with()
        self.assertEqual(run.call_args.args[0], ["adb", "-H", "127.0.0.1", "-P", "5037", "devices", "-l"])

    def test_default_and_physical_modes_never_boot(self):
        with managed(dict(self.android, manage_virtual=False), self.report):
            pass
        self.assertNotIn("lifecycle", self.report)
        for option in ({"usb": True}, {"transport": "shared-wda"}, {"transport": "wireless"}):
            with self.assertRaises(RuntimeError), managed(dict(self.android, **option), self.report):
                self.fail()
        self._Server.assert_not_called()
        self._run.assert_not_called()

    def test_ios_only_the_selected_available_runtime(self):
        row = dict(udid=self.ios["device"], state="Shutdown", dataPath="/", isAvailable=True)
        for runtime in ("iOS", "watchOS"):
            self._run.return_value = json.dumps({"devices": {
                "com.apple.CoreSimulator.SimRuntime." + runtime + "-26-0": [row]}})
            if runtime == "iOS":
                self.assertEqual(_sim_state(self.ios["device"]), "Shutdown")
            else:
                with self.assertRaises(RuntimeError):
                    _sim_state(self.ios["device"])

    @patch("lifecycle._sim_state", return_value="Booted")
    def test_existing_simulator_preserved(self, current):
        with managed(self.ios, self.report):
            pass
        self.assertEqual(self.report["lifecycle"]["cleanup"], "PRESERVED")
        self.assertEqual([c.args[2] for c in self._run.call_args_list], ["bootstatus"])

    @patch("lifecycle._sim_state", side_effect=["Shutdown", "Booted", "Shutdown"])
    def test_new_simulator_shutdown_on_interruption(self, current):
        with self.assertRaises(KeyboardInterrupt), managed(self.ios, self.report):
            raise KeyboardInterrupt
        self.assertEqual([c.args[2] for c in self._run.call_args_list], ["boot", "bootstatus", "shutdown"])
        self.assertEqual(self.report["lifecycle"]["cleanup"], "STOPPED")
        self.assertEqual(self.IOS.return_value.check_connection.call_count, 2)

    @patch("lifecycle._sim_state", return_value="Shutdown")
    def test_failed_readiness_preserves_original_exception(self, current):
        self.IOS.return_value.check_connection.side_effect = RuntimeError("not ready")
        with self.assertRaisesRegex(RuntimeError, "not ready"), managed(self.ios, self.report):
            self.fail()
        self.assertEqual(self.report["cleanup_status"], "BLOCKED")
        self.assertEqual(self.report["lifecycle"]["cleanup"], "UNCONFIRMED")

    @patch("lifecycle._sim_state", side_effect=["Shutdown", "Booted"])
    def test_foreign_session_or_changed_listener_blocks_shutdown(self, current):
        self.IOS.return_value.check_connection.side_effect = [None, RuntimeError("busy")]
        with managed(self.ios, self.report):
            pass
        self.assertEqual(self.report["cleanup_status"], "BLOCKED")
        self.assertNotIn("shutdown", [c.args[2] for c in self._run.call_args_list])

    def test_existing_emulator_preserved_and_name_verified(self):
        self.server.emulators.return_value = {"emulator-5554": "device"}
        with managed(self.android, self.report):
            pass
        self.assertFalse(self.report["lifecycle"]["started_here"])
        self.server.name.return_value = "Other"
        with self.assertRaisesRegex(RuntimeError, "does not match"), managed(self.android, self.report):
            self.fail()
        self._launch.assert_not_called()

    def test_mismatched_serial_existing_avd_and_bad_port_do_not_launch(self):
        self.server.emulators.return_value = {"emulator-5556": "device"}
        for job in (self.android, dict(self.android, device="emulator-5555"),
                    dict(self.android, avd="../other")):
            with self.assertRaises(RuntimeError), managed(job, self.report):
                self.fail()
        self._launch.assert_not_called()

    @patch("lifecycle.time.sleep")
    def test_delayed_transport_removal(self, sleep):
        live = {"emulator-5554": "device"}
        self.server.emulators.side_effect = [{}, live, live, live, {"emulator-5554": "offline"}, {}]
        with managed(self.android, self.report):
            pass
        self.assertEqual(sleep.call_count, 2)
        self.child.terminate.assert_called_once()
        self.assertEqual(self.report["lifecycle"]["cleanup"], "STOPPED")

    @patch("lifecycle.time.monotonic", side_effect=[0, 1, 12])
    def test_reused_emulator_port_times_out_without_another_kill(self, clock):
        live = {"emulator-5554": "device"}
        self.server.emulators.side_effect = [{}, live, live, live]
        with managed(self.android, self.report):
            pass
        self.child.terminate.assert_called_once()
        self.assertEqual(self.report["cleanup_status"], "BLOCKED")
        self.assertEqual(self.report["lifecycle"]["cleanup"], "UNCONFIRMED")

    def test_new_emulator_terminates_only_its_process(self):
        live = {"emulator-5554": "device"}
        self.server.emulators.side_effect = [{}, live, live, {}]
        with managed(self.android, self.report):
            self.assertTrue(self.report["lifecycle"]["ready"])
        self.child.terminate.assert_called_once()
        self.assertEqual(self.report["cleanup_status"], "PASS")
        self.assertEqual(self.report["lifecycle"]["cleanup"], "STOPPED")

    def test_console_replacement_or_focus_change_preserves_process(self):
        live = {"emulator-5554": "device"}
        self.server.emulators.side_effect = [{}, live, live]
        self.Android.return_value._foreground.side_effect = RuntimeError("focus changed")
        with managed(self.android, self.report):
            pass
        self.child.terminate.assert_not_called()
        self.assertEqual(self.report["cleanup_status"], "BLOCKED")
        self._run.return_value = b"322"
        with self.assertRaises(RuntimeError):
            _owns(self.child, 5554)

    def test_driver_cleanup_problem_keeps_target(self):
        live = {"emulator-5554": "device"}
        self.server.emulators.side_effect = [{}, live]
        with managed(self.android, self.report):
            self.report.update(cleanup_status="BLOCKED", cleanup_errors=["original"])
        self.child.terminate.assert_not_called()
        self.assertEqual(len(self.report["cleanup_errors"]), 2)
        self.assertEqual(self.report["cleanup_errors"][0], "original")

"""Hermetic tests for powers/system.py (10 system powers, trilingual).

Covers: phrase->id matching per language, slot validation, run ok/fail
with OS primitives mocked, timer schedule/list/cancel, verify helpers.
No live network, process spawn, TTS, or GUI automation.
"""
import re
import unittest
from unittest.mock import MagicMock, patch

import actions
import powers.system as psys


_MODULE_PATCHERS = []


def setUpModule():
    def _block(target_name):
        def _guarded(*args, **kwargs):
            raise AssertionError(
                f"Hermetic test violation: {target_name} attempted without mock in unit tests!")
        return _guarded

    _MODULE_PATCHERS.append(patch("urllib.request.urlopen", side_effect=_block("urllib.request.urlopen")))
    _MODULE_PATCHERS.append(patch("subprocess.Popen", side_effect=_block("subprocess.Popen")))
    _MODULE_PATCHERS.append(patch("subprocess.run", side_effect=_block("subprocess.run")))
    _MODULE_PATCHERS.append(patch("subprocess.call", side_effect=_block("subprocess.call")))
    _MODULE_PATCHERS.append(patch("os.system", side_effect=_block("os.system")))
    _MODULE_PATCHERS.append(patch("os.startfile", side_effect=_block("os.startfile"), create=True))
    _MODULE_PATCHERS.append(patch("speaker.say", side_effect=_block("speaker.say")))
    _MODULE_PATCHERS.append(patch("webbrowser.open", side_effect=_block("webbrowser.open")))

    for method in ("click", "doubleClick", "tripleClick", "rightClick", "middleClick",
                   "mouseDown", "mouseUp", "moveTo", "move", "moveRel", "dragTo", "dragRel",
                   "press", "keyDown", "keyUp", "hotkey", "typewrite", "write", "scroll",
                   "screenshot"):
        if hasattr(actions.pyautogui, method):
            _MODULE_PATCHERS.append(
                patch.object(actions.pyautogui, method, side_effect=_block(f"pyautogui.{method}")))

    _MODULE_PATCHERS.append(patch("time.sleep", return_value=None))

    try:
        import sounddevice as sd
        for attr in ("InputStream", "OutputStream", "RawInputStream", "Stream", "rec", "play"):
            if hasattr(sd, attr):
                _MODULE_PATCHERS.append(patch.object(sd, attr, side_effect=_block(f"sounddevice.{attr}")))
    except ImportError:
        pass
    try:
        import win32gui
        _MODULE_PATCHERS.append(patch("win32gui.GetForegroundWindow", side_effect=_block("win32gui.GetForegroundWindow")))
        _MODULE_PATCHERS.append(patch("win32gui.GetWindowText", side_effect=_block("win32gui.GetWindowText")))
    except ImportError:
        pass
    try:
        import pygetwindow as gw
        _MODULE_PATCHERS.append(patch.object(gw, "getActiveWindow", side_effect=_block("pygetwindow.getActiveWindow")))
    except ImportError:
        pass

    for p in _MODULE_PATCHERS:
        p.start()


def tearDownModule():
    for p in reversed(_MODULE_PATCHERS):
        try:
            p.stop()
        except Exception:
            pass
    _MODULE_PATCHERS.clear()
    try:
        psys._clear_timers_for_tests()
    except Exception:
        pass


class FakeTimer:
    """Lightweight stand-in for threading.Timer (never waits)."""
    instances = []

    def __init__(self, delay, fn, args=()):
        self.delay = delay
        self.fn = fn
        self.args = args
        self.daemon = False
        self.cancelled = False
        self.started = False
        FakeTimer.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


def _power_by_id(pid):
    for p in psys.get_powers():
        if p["id"] == pid:
            return p
    return None


class PowerTableTests(unittest.TestCase):
    def test_ten_powers_with_required_shape(self):
        powers = psys.get_powers()
        self.assertEqual(len(powers), 10)
        ids = sorted(p["id"] for p in powers)
        self.assertEqual(ids, sorted(["volume", "brightness", "wifi_bluetooth",
                                      "battery", "cleanup_capture", "dnd",
                                      "settings", "kill_app", "sysinfo", "timer"]))
        for p in powers:
            self.assertIn("id", p)
            self.assertIn("phrases", p)
            self.assertIn("slots", p)
            self.assertIn("run", p)
            self.assertTrue(callable(p["run"]))
            for lang in ("en", "hi_roman", "hi_deva"):
                self.assertIn(lang, p["phrases"], f"{p['id']} missing {lang}")
                self.assertTrue(len(p["phrases"][lang]) >= 1,
                                f"{p['id']} needs >=1 {lang} phrase")
                for pat in p["phrases"][lang]:
                    re.compile(pat)  # must be valid regex
            if "verify" in p:
                self.assertTrue(callable(p["verify"]))

    def test_slots_have_questions_and_required_flags(self):
        by_id = {p["id"]: p for p in psys.get_powers()}
        self.assertTrue(by_id["volume"]["slots"]["direction"]["required"])
        self.assertTrue(by_id["brightness"]["slots"]["direction"]["required"])
        self.assertTrue(by_id["wifi_bluetooth"]["slots"]["device"]["required"])
        self.assertTrue(by_id["cleanup_capture"]["slots"]["task"]["required"])
        self.assertTrue(by_id["settings"]["slots"]["page"]["required"])
        self.assertTrue(by_id["kill_app"]["slots"]["app"]["required"])
        self.assertTrue(by_id["timer"]["slots"]["kind"]["required"])
        # Optional slots default correctly
        self.assertFalse(by_id["wifi_bluetooth"]["slots"]["state"]["required"])
        self.assertFalse(by_id["battery"]["slots"]["mode"]["required"])
        self.assertFalse(by_id["sysinfo"]["slots"]["topic"]["required"])


class PhraseMatchingTests(unittest.TestCase):
    def assertMatches(self, text, expected_id):
        self.assertEqual(psys.match_power_id(text), expected_id,
                         f"{text!r} should match {expected_id}")

    def test_volume_trilingual(self):
        self.assertMatches("volume up", "volume")
        self.assertMatches("volume badhao", "volume")
        self.assertMatches("आवाज़ बढ़ाओ", "volume")
        self.assertMatches("awaaz kam karo", "volume")
        self.assertMatches("आवाज़ बंद करो", "volume")

    def test_brightness_trilingual(self):
        self.assertMatches("brightness up", "brightness")
        self.assertMatches("brightness badhao", "brightness")
        self.assertMatches("ब्राइटनेस बढ़ाओ", "brightness")
        self.assertMatches("broshni kam karo", "brightness")
        self.assertMatches("रोशनी कम करो", "brightness")

    def test_wifi_bluetooth_trilingual(self):
        self.assertMatches("turn on wifi", "wifi_bluetooth")
        self.assertMatches("wifi on karo", "wifi_bluetooth")
        self.assertMatches("वाईफाई चालू करो", "wifi_bluetooth")
        self.assertMatches("turn off bluetooth", "wifi_bluetooth")
        self.assertMatches("bluetooth band karo", "wifi_bluetooth")
        self.assertMatches("ब्लूटूथ बंद करो", "wifi_bluetooth")

    def test_battery_trilingual(self):
        self.assertMatches("battery status", "battery")
        self.assertMatches("battery kitni hai", "battery")
        self.assertMatches("बैटरी कितनी है", "battery")

    def test_cleanup_capture_trilingual(self):
        self.assertMatches("empty recycle bin", "cleanup_capture")
        self.assertMatches("recycle bin khali karo", "cleanup_capture")
        self.assertMatches("रीसायकल बिन खाली करो", "cleanup_capture")
        self.assertMatches("take screenshot", "cleanup_capture")
        self.assertMatches("screenshot lo", "cleanup_capture")
        self.assertMatches("स्क्रीनशॉट लो", "cleanup_capture")
        self.assertMatches("read clipboard", "cleanup_capture")
        self.assertMatches("clipboard padho", "cleanup_capture")
        self.assertMatches("क्लिपबोर्ड पढ़ो", "cleanup_capture")

    def test_dnd_trilingual(self):
        self.assertMatches("turn on do not disturb", "dnd")
        self.assertMatches("dnd on karo", "dnd")
        self.assertMatches("डू नॉट डिस्टर्ब", "dnd")

    def test_settings_trilingual(self):
        self.assertMatches("open wifi settings", "settings")
        self.assertMatches("settings kholo", "settings")
        self.assertMatches("सेटिंग्स खोलो", "settings")

    def test_kill_trilingual(self):
        self.assertMatches("kill chrome", "kill_app")
        self.assertMatches("kill karo", "kill_app")
        self.assertMatches("क्रोम बंद करो", "kill_app")

    def test_sysinfo_trilingual(self):
        self.assertMatches("what is my ip address", "sysinfo")
        self.assertMatches("ip address batao", "sysinfo")
        self.assertMatches("आईपी एड्रेस", "sysinfo")
        self.assertMatches("disk space", "sysinfo")
        self.assertMatches("uptime", "sysinfo")

    def test_timer_trilingual(self):
        self.assertMatches("remind me in 20 minutes to drink water", "timer")
        self.assertMatches("20 minute me yaad dilao", "timer")
        self.assertMatches("20 मिनट में याद दिलाओ", "timer")
        self.assertMatches("schedule shutdown in 30 minutes", "timer")
        self.assertMatches("list reminders", "timer")
        self.assertMatches("cancel shutdown", "timer")

    def test_no_match_returns_none(self):
        self.assertIsNone(psys.match_power("xyzzy plugh nonsense qqq"))
        self.assertIsNone(psys.match_power(""))
        self.assertIsNone(psys.match_power_id(""))


class SlotValidationTests(unittest.TestCase):
    def setUp(self):
        psys._clear_timers_for_tests()

    def tearDown(self):
        psys._clear_timers_for_tests()

    def test_volume_needs_direction(self):
        ok, msg = _power_by_id("volume")["run"]({})
        self.assertFalse(ok)
        self.assertIn("Volume", msg)

    def test_brightness_needs_direction(self):
        ok, _ = _power_by_id("brightness")["run"]({})
        self.assertFalse(ok)

    def test_wifi_needs_device(self):
        ok, msg = _power_by_id("wifi_bluetooth")["run"]({})
        self.assertFalse(ok)
        self.assertIn("WiFi", msg)

    def test_cleanup_needs_task(self):
        ok, _ = _power_by_id("cleanup_capture")["run"]({})
        self.assertFalse(ok)

    def test_settings_needs_page(self):
        ok, msg = _power_by_id("settings")["run"]({})
        self.assertFalse(ok)
        self.assertIn("settings", msg.lower())

    def test_kill_needs_app(self):
        ok, msg = _power_by_id("kill_app")["run"]({})
        self.assertFalse(ok)
        self.assertIn("frozen", msg.lower())

    def test_timer_reminder_needs_minutes(self):
        ok, msg = _power_by_id("timer")["run"]({"kind": "reminder"})
        self.assertFalse(ok)
        self.assertIn("minutes", msg.lower())

    def test_timer_cancel_needs_id(self):
        ok, _ = _power_by_id("timer")["run"]({"kind": "cancel"})
        self.assertFalse(ok)

    def test_timer_unknown_kind_rejected(self):
        ok, _ = _power_by_id("timer")["run"]({"kind": "teleport", "minutes": 5})
        self.assertFalse(ok)

    def test_sysinfo_unknown_topic_rejected(self):
        ok, _ = _power_by_id("sysinfo")["run"]({"topic": "nonsense-topic-xyz"})
        self.assertFalse(ok)


class RunOkFailTests(unittest.TestCase):
    def setUp(self):
        psys._clear_timers_for_tests()

    def tearDown(self):
        psys._clear_timers_for_tests()

    def test_volume_up_down_mute_ok(self):
        with patch.object(actions, "do_system") as sys_mock:
            ok, _ = _power_by_id("volume")["run"]({"direction": "up"})
            self.assertTrue(ok)
            sys_mock.assert_called_once_with("vol_up")
        with patch.object(actions, "do_system") as sys_mock:
            ok, _ = _power_by_id("volume")["run"]({"direction": "down"})
            self.assertTrue(ok)
            sys_mock.assert_called_once_with("vol_down")
        with patch.object(actions, "do_system") as sys_mock:
            ok, _ = _power_by_id("volume")["run"]({"direction": "mute"})
            self.assertTrue(ok)
            sys_mock.assert_called_once_with("mute")

    def test_volume_fail_reports_false(self):
        with patch.object(actions, "do_system", side_effect=RuntimeError("boom")):
            ok, msg = _power_by_id("volume")["run"]({"direction": "up"})
            self.assertFalse(ok)
            self.assertIn("boom", msg)

    def test_brightness_ok_fail(self):
        fake = MagicMock()
        fake.stdout = "CurrentBrightness\n50\n"
        fake.returncode = 0
        with patch.object(psys.subprocess, "run", return_value=fake) as run_mock:
            ok, msg = _power_by_id("brightness")["run"]({"direction": "up"})
            self.assertTrue(ok)
            self.assertIn("Brightness", msg)
            self.assertTrue(run_mock.called)
        with patch.object(psys.subprocess, "run", side_effect=RuntimeError("wmi dead")):
            ok, _ = _power_by_id("brightness")["run"]({"direction": "down"})
            self.assertFalse(ok)

    def test_wifi_on_off_ok_fail(self):
        fake = MagicMock()
        fake.returncode = 0
        with patch.object(psys.subprocess, "run", return_value=fake):
            ok, msg = _power_by_id("wifi_bluetooth")["run"]({"device": "wifi", "state": "on"})
            self.assertTrue(ok)
            self.assertIn("WiFi", msg)
        with patch.object(psys.subprocess, "run", side_effect=OSError("netsh dead")):
            ok, _ = _power_by_id("wifi_bluetooth")["run"]({"device": "wifi", "state": "off"})
            self.assertFalse(ok)

    def test_bluetooth_routes_through_settings(self):
        with patch.object(actions, "do_open", return_value=True) as opened:
            ok, _ = _power_by_id("wifi_bluetooth")["run"]({"device": "bluetooth", "state": "on"})
            self.assertTrue(ok)
            opened.assert_called_once_with("bluetooth")
        with patch.object(actions, "do_open", side_effect=RuntimeError("nope")):
            ok, _ = _power_by_id("wifi_bluetooth")["run"]({"device": "bluetooth", "state": "off"})
            self.assertFalse(ok)

    def test_battery_status_ok_and_saver(self):
        fake = MagicMock()
        fake.stdout = "EstimatedChargeRemaining=87\nBatteryStatus=1\n"
        fake.returncode = 0
        with patch.object(psys.subprocess, "run", return_value=fake):
            ok, msg = _power_by_id("battery")["run"]({})
            self.assertTrue(ok)
            self.assertIn("87", msg)
        with patch.object(actions, "do_open", return_value=True) as opened:
            ok, _ = _power_by_id("battery")["run"]({"mode": "saver"})
            self.assertTrue(ok)
            opened.assert_called_once_with("battery")
        with patch.object(psys.subprocess, "run", side_effect=RuntimeError("wmic dead")):
            ok, _ = _power_by_id("battery")["run"]({"mode": "status"})
            self.assertFalse(ok)

    def test_cleanup_empty_recycle_ok_fail(self):
        fake = MagicMock()
        fake.returncode = 0
        with patch.object(psys.subprocess, "run", return_value=fake):
            ok, _ = _power_by_id("cleanup_capture")["run"]({"task": "empty recycle bin"})
            self.assertTrue(ok)
        with patch.object(psys.subprocess, "run", side_effect=OSError("ps dead")):
            ok, _ = _power_by_id("cleanup_capture")["run"]({"task": "empty recycle bin"})
            self.assertFalse(ok)

    def test_cleanup_screenshot_ok_fail(self):
        with patch.object(actions, "do_system") as sys_mock:
            ok, _ = _power_by_id("cleanup_capture")["run"]({"task": "screenshot"})
            self.assertTrue(ok)
            sys_mock.assert_called_once_with("screenshot")
        with patch.object(actions, "do_system", side_effect=RuntimeError("shot dead")):
            ok, _ = _power_by_id("cleanup_capture")["run"]({"task": "screenshot"})
            self.assertFalse(ok)

    def test_cleanup_clipboard_readback(self):
        with patch("pyperclip.paste", return_value="hello clipboard"):
            ok, msg = _power_by_id("cleanup_capture")["run"]({"task": "clipboard"})
            self.assertTrue(ok)
            self.assertIn("hello", msg)
        with patch("pyperclip.paste", return_value="   "):
            ok, _ = _power_by_id("cleanup_capture")["run"]({"task": "clipboard"})
            self.assertFalse(ok)

    def test_dnd_toggle_ok_fail(self):
        with patch.object(actions, "do_press") as press_mock:
            ok, _ = _power_by_id("dnd")["run"]({"state": "on"})
            self.assertTrue(ok)
            press_mock.assert_called_once_with("win+n")
        with patch.object(actions, "do_press", side_effect=RuntimeError("keys dead")):
            ok, _ = _power_by_id("dnd")["run"]({})
            self.assertFalse(ok)

    def test_settings_ok_fail(self):
        with patch.object(actions, "do_open", return_value=True):
            ok, _ = _power_by_id("settings")["run"]({"page": "wifi"})
            self.assertTrue(ok)
        with patch.object(actions, "do_open", return_value=False):
            ok, _ = _power_by_id("settings")["run"]({"page": "wifi"})
            self.assertFalse(ok)
        with patch.object(actions, "do_open", side_effect=RuntimeError("open dead")):
            ok, _ = _power_by_id("settings")["run"]({"page": "display"})
            self.assertFalse(ok)

    def test_kill_ok_fail(self):
        with patch.object(actions, "do_kill") as kill_mock:
            ok, msg = _power_by_id("kill_app")["run"]({"app": "chrome"})
            self.assertTrue(ok)
            kill_mock.assert_called_once_with("chrome")
            self.assertIn("chrome", msg)
        with patch.object(actions, "do_kill", side_effect=RuntimeError("kill dead")):
            ok, _ = _power_by_id("kill_app")["run"]({"app": "chrome"})
            self.assertFalse(ok)

    def test_sysinfo_topics_ok(self):
        with patch.object(psys.socket, "gethostbyname", return_value="192.168.1.5"):
            ok, msg = _power_by_id("sysinfo")["run"]({"topic": "ip"})
            self.assertTrue(ok)
            self.assertIn("192.168.1.5", msg)
        fake_usage = MagicMock()
        # shutil.disk_usage returns (total, used, free)
        with patch.object(psys.shutil, "disk_usage",
                          return_value=(100 * 1024 ** 3, 60 * 1024 ** 3, 40 * 1024 ** 3)):
            ok, msg = _power_by_id("sysinfo")["run"]({"topic": "disk"})
            self.assertTrue(ok)
            self.assertIn("40", msg)
        fake = MagicMock()
        fake.stdout = "FreePhysicalMemory=4000000\nTotalVisibleMemorySize=8000000\n"
        fake.returncode = 0
        with patch.object(psys.subprocess, "run", return_value=fake):
            ok, msg = _power_by_id("sysinfo")["run"]({"topic": "ram"})
            self.assertTrue(ok)
            self.assertIn("RAM", msg)
        ok, msg = _power_by_id("sysinfo")["run"]({"topic": "uptime"})
        self.assertTrue(ok)
        self.assertIn("Uptime", msg)
        with patch.object(psys.socket, "gethostbyname", return_value="10.0.0.2"), \
                patch.object(psys.shutil, "disk_usage",
                             return_value=(100 * 1024 ** 3, 50 * 1024 ** 3, 50 * 1024 ** 3)), \
                patch.object(psys.subprocess, "run", return_value=fake), \
                patch.object(actions, "do_say"):
            ok, msg = _power_by_id("sysinfo")["run"]({})
            self.assertTrue(ok)
            self.assertIn("IP", msg)


class TimerRegistryTests(unittest.TestCase):
    def setUp(self):
        FakeTimer.instances.clear()
        psys._clear_timers_for_tests()

    def tearDown(self):
        psys._clear_timers_for_tests()
        FakeTimer.instances.clear()

    def test_parse_minutes_trilingual(self):
        self.assertEqual(psys._parse_minutes(20), 20.0)
        self.assertEqual(psys._parse_minutes("20 minutes"), 20.0)
        self.assertEqual(psys._parse_minutes("२० मिनट"), 20.0)
        self.assertIsNone(psys._parse_minutes(None))
        self.assertIsNone(psys._parse_minutes("no digits here"))
        self.assertEqual(psys._extract_minutes_from_text("remind me in 20 minutes to stretch"), 20.0)
        self.assertEqual(psys._extract_minutes_from_text("20 मिनट में याद दिलाओ"), 20.0)

    def test_schedule_list_cancel_reminder(self):
        with patch.object(psys.threading, "Timer", FakeTimer):
            tid = psys.schedule_reminder(20, "drink water")
            self.assertTrue(tid.startswith("reminder_"))
            self.assertEqual(len(FakeTimer.instances), 1)
            self.assertAlmostEqual(FakeTimer.instances[0].delay, 20 * 60.0)
            items = psys.list_timers()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], tid)
            self.assertTrue(psys.cancel_timer(tid))
            self.assertEqual(psys.list_timers(), [])
            self.assertFalse(psys.cancel_timer(tid))

    def test_schedule_shutdown_and_cancel(self):
        with patch.object(psys.threading, "Timer", FakeTimer):
            tid = psys.schedule_shutdown(30)
            self.assertTrue(tid.startswith("shutdown_"))
            items = psys.list_timers()
            self.assertEqual(len(items), 1)
            self.assertTrue(psys.cancel_timer(tid))

    def test_run_reminder_end_to_end(self):
        with patch.object(psys.threading, "Timer", FakeTimer):
            ok, msg = _power_by_id("timer")["run"](
                {"kind": "reminder", "minutes": 20, "message": "stretch"})
            self.assertTrue(ok)
            self.assertIn("20", msg)
            self.assertIn("stretch", msg)
            self.assertEqual(len(psys.list_timers()), 1)

    def test_run_reminder_from_raw_text(self):
        with patch.object(psys.threading, "Timer", FakeTimer):
            ok, msg = _power_by_id("timer")["run"](
                {"text": "remind me in 20 minutes to drink water"})
            self.assertTrue(ok)
            self.assertIn("drink water", msg)

    def test_run_list_and_cancel(self):
        with patch.object(psys.threading, "Timer", FakeTimer):
            psys.schedule_reminder(5, "a")
            psys.schedule_shutdown(10)
            ok, msg = _power_by_id("timer")["run"]({"kind": "list"})
            self.assertTrue(ok)
            self.assertIn("reminder_", msg)
            tid = psys.list_timers()[0]["id"]
            ok, _ = _power_by_id("timer")["run"]({"kind": "cancel", "timer_id": tid})
            self.assertTrue(ok)
            self.assertEqual(len(psys.list_timers()), 1)

    def test_run_cancel_unknown_fails(self):
        ok, _ = _power_by_id("timer")["run"]({"kind": "cancel", "timer_id": "reminder_9999"})
        self.assertFalse(ok)

    def test_run_shutdown_schedules(self):
        with patch.object(psys.threading, "Timer", FakeTimer):
            ok, msg = _power_by_id("timer")["run"](
                {"kind": "shutdown", "minutes": 15})
            self.assertTrue(ok)
            self.assertIn("15", msg)

    def test_fire_reminder_speaks_and_clears(self):
        with patch.object(psys.threading, "Timer", FakeTimer), \
                patch.object(actions, "do_say") as say_mock:
            tid = psys.schedule_reminder(1, "take a break")
            psys._fire_reminder(tid)
            say_mock.assert_called_once_with("take a break")
            self.assertEqual(psys.list_timers(), [])

    def test_fire_shutdown_calls_power(self):
        with patch.object(psys.threading, "Timer", FakeTimer), \
                patch.object(actions, "do_power") as power_mock:
            tid = psys.schedule_shutdown(1)
            psys._fire_shutdown(tid)
            power_mock.assert_called_once_with("shutdown")
            self.assertEqual(psys.list_timers(), [])


class VerifyTests(unittest.TestCase):
    def setUp(self):
        psys._clear_timers_for_tests()

    def tearDown(self):
        psys._clear_timers_for_tests()

    def test_verify_volume_always_true(self):
        self.assertTrue(_power_by_id("volume")["verify"]({"direction": "up"}))

    def test_verify_kill_reflects_window_state(self):
        with patch.object(actions, "activate_app_window", return_value=False):
            self.assertTrue(_power_by_id("kill_app")["verify"]({"app": "chrome"}))
        with patch.object(actions, "activate_app_window", return_value=True):
            self.assertFalse(_power_by_id("kill_app")["verify"]({"app": "chrome"}))

    def test_verify_settings_delegates(self):
        import verification
        with patch.object(verification, "verify_app_active", return_value=True) as v:
            self.assertTrue(_power_by_id("settings")["verify"]({"page": "wifi"}))
            v.assert_called()
        with patch.object(verification, "verify_app_active", return_value=False):
            self.assertFalse(_power_by_id("settings")["verify"]({"page": "wifi"}))

    def test_verify_screenshot_checks_file(self):
        import verification
        with patch.object(verification, "verify_file_written", return_value=True):
            self.assertTrue(_power_by_id("cleanup_capture")["verify"]({"task": "screenshot"}))
        with patch.object(verification, "verify_file_written", return_value=False):
            self.assertFalse(_power_by_id("cleanup_capture")["verify"]({"task": "screenshot"}))


if __name__ == "__main__":
    unittest.main()

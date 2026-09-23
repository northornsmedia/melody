"""Hermetic tests for app-identity window matching + multi-match disambiguation.

Covers: process/exe-name matching, ' - App' suffix stripping, single-match
instant focus (no questions), multi-match ask_user with digit / number-word /
ordinal selection (EN + Hinglish + Devanagari), cancel words, 20s expiry,
own-console guard, and 'existing X window' / 'go to X window' routing.
"""

import contextlib
import unittest
from unittest.mock import MagicMock, patch

import actions


_MODULE_PATCHERS = []


def setUpModule():
    # Strict hermetic barrier (mirrors tests/test_fast_path.py conventions).
    def _block(target_name):
        def _guarded(*args, **kwargs):
            raise AssertionError(f"Hermetic test violation: {target_name} attempted without mock in unit tests!")
        return _guarded

    _MODULE_PATCHERS.append(patch("urllib.request.urlopen", side_effect=_block("urllib.request.urlopen")))
    _MODULE_PATCHERS.append(patch("subprocess.Popen", side_effect=_block("subprocess.Popen")))
    _MODULE_PATCHERS.append(patch("subprocess.run", side_effect=_block("subprocess.run")))
    _MODULE_PATCHERS.append(patch("subprocess.call", side_effect=_block("subprocess.call")))
    _MODULE_PATCHERS.append(patch("os.system", side_effect=_block("os.system")))
    _MODULE_PATCHERS.append(patch("os.startfile", side_effect=_block("os.startfile"), create=True))
    _MODULE_PATCHERS.append(patch("speaker.say", side_effect=_block("speaker.say")))
    _MODULE_PATCHERS.append(patch("webbrowser.open", side_effect=_block("webbrowser.open")))

    pyautogui_methods = [
        "click", "doubleClick", "tripleClick", "rightClick", "middleClick",
        "mouseDown", "mouseUp", "moveTo", "move", "moveRel", "dragTo", "dragRel",
        "press", "keyDown", "keyUp", "hotkey", "typewrite", "write", "scroll", "screenshot"
    ]
    for method in pyautogui_methods:
        if hasattr(actions.pyautogui, method):
            _MODULE_PATCHERS.append(patch.object(actions.pyautogui, method, side_effect=_block(f"pyautogui.{method}")))

    _MODULE_PATCHERS.append(patch("time.sleep", return_value=None))

    try:
        import sounddevice as sd
        _MODULE_PATCHERS.append(patch.object(sd, "InputStream", side_effect=_block("sounddevice.InputStream")))
        _MODULE_PATCHERS.append(patch.object(sd, "OutputStream", side_effect=_block("sounddevice.OutputStream")))
        _MODULE_PATCHERS.append(patch.object(sd, "RawInputStream", side_effect=_block("sounddevice.RawInputStream")))
        _MODULE_PATCHERS.append(patch.object(sd, "Stream", side_effect=_block("sounddevice.Stream")))
        _MODULE_PATCHERS.append(patch.object(sd, "rec", side_effect=_block("sounddevice.rec")))
        _MODULE_PATCHERS.append(patch.object(sd, "play", side_effect=_block("sounddevice.play")))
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


def _reset_pending():
    actions._PENDING_CONTEXT = None
    actions._PENDING_QUESTION = None
    actions._PENDING_TIME = 0.0
    actions._PENDING_WINDOW_CHOICES = []
    actions._PENDING_WINDOW_TARGET = ""


@contextlib.contextmanager
def _mock_windows(specs):
    """Mock pygetwindow + win32 plumbing for specs: [(title, exe, minimized?)]."""
    wins = []
    pid_of = {}
    exe_of = {}
    for i, spec in enumerate(specs):
        title, exe = spec[0], spec[1]
        minimized = spec[2] if len(spec) > 2 else False
        hwnd = 1000 + i
        pid = 5000 + i
        w = MagicMock()
        w.title = title
        w._hWnd = hwnd
        w.isMinimized = minimized
        w.restore = MagicMock()
        wins.append(w)
        pid_of[hwnd] = pid
        exe_of[pid] = f"C:\\Fake\\{exe}"
    import win32gui
    import win32process
    import win32api
    with patch("pygetwindow.getAllWindows", return_value=wins), \
         patch.object(win32gui, "ShowWindow") as show, \
         patch.object(win32gui, "SetForegroundWindow") as fg, \
         patch.object(win32process, "GetWindowThreadProcessId",
                      side_effect=lambda h: (0, pid_of.get(h, 0))), \
         patch.object(win32api, "OpenProcess", side_effect=lambda *a: a[2]), \
         patch.object(win32api, "CloseHandle", return_value=None), \
         patch.object(win32process, "GetModuleFileNameEx",
                      side_effect=lambda h, m: exe_of.get(h, "")), \
         patch.object(actions.pyautogui, "press") as press:
        yield {"windows": wins, "show": show, "fg": fg, "press": press}


def _say_texts(say_mock):
    return [str(c.args[0]) if c.args else "" for c in say_mock.call_args_list]


class WindowTitleNormalizationTests(unittest.TestCase):
    def setUp(self):
        _reset_pending()

    def tearDown(self):
        _reset_pending()

    def test_suffix_stripping_is_case_insensitive(self):
        self.assertEqual(actions._normalize_window_title("Budget Q3 - Google Chrome"), "budget q3")
        self.assertEqual(actions._normalize_window_title("main.py - Antigravity"), "main.py")
        self.assertEqual(actions._normalize_window_title("Untitled - NOTEPAD"), "untitled")
        self.assertEqual(actions._normalize_window_title("Google Chrome"), "google chrome")
        self.assertEqual(actions._normalize_window_title("  Quarterly Report - Microsoft Edge  "), "quarterly report")

    def test_target_exe_names_cover_aliases_and_generic_fallback(self):
        self.assertIn("chrome.exe", actions._target_exe_names("chrome"))
        self.assertIn("code.exe", actions._target_exe_names("vscode"))
        self.assertIn("code.exe", actions._target_exe_names("visual studio code"))
        self.assertIn("antigravity.exe", actions._target_exe_names("antigravity"))
        self.assertIn("msedge.exe", actions._target_exe_names("edge"))

    def test_parse_window_selection_digits_words_ordinals_trilingual(self):
        self.assertEqual(actions.parse_window_selection("2", 4), 1)
        self.assertEqual(actions.parse_window_selection("two", 4), 1)
        self.assertEqual(actions.parse_window_selection("second", 4), 1)
        self.assertEqual(actions.parse_window_selection("second one", 4), 1)
        self.assertEqual(actions.parse_window_selection("2nd", 4), 1)
        self.assertEqual(actions.parse_window_selection("first", 4), 0)
        self.assertEqual(actions.parse_window_selection("one", 4), 0)
        self.assertEqual(actions.parse_window_selection("1", 4), 0)
        self.assertEqual(actions.parse_window_selection("third", 4), 2)
        self.assertEqual(actions.parse_window_selection("dusra", 4), 1)
        self.assertEqual(actions.parse_window_selection("pehla", 4), 0)
        self.assertEqual(actions.parse_window_selection("दूसरा", 4), 1)
        self.assertEqual(actions.parse_window_selection("पहला", 4), 0)
        self.assertIsNone(actions.parse_window_selection("9", 2))
        self.assertIsNone(actions.parse_window_selection("gibberish choice", 4))
        self.assertIsNone(actions.parse_window_selection("", 4))


class ProcessNameMatchingTests(unittest.TestCase):
    def setUp(self):
        _reset_pending()
        actions.SESSION.clear()

    def tearDown(self):
        _reset_pending()
        actions.SESSION.clear()

    def test_process_name_match_finds_chrome_by_exe(self):
        specs = [("Quarterly Planning", "chrome.exe"), ("Notes.txt", "notepad.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say") as say_mock:
            self.assertTrue(actions.do_open("chrome"))
            ctx["fg"].assert_called_once_with(1000)
            self.assertIn("Switching to chrome", _say_texts(say_mock))

    def test_suffix_title_still_matches_app(self):
        specs = [("Budget Q3 - Google Chrome", "chrome.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say"):
            self.assertTrue(actions.activate_app_window("chrome"))
            ctx["fg"].assert_called_once_with(1000)

    def test_single_match_focuses_immediately_without_questions(self):
        specs = [("main.py - Antigravity", "antigravity.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say") as say_mock, \
                patch.object(actions, "ask_user") as ask_mock:
            self.assertTrue(actions.activate_app_window("antigravity"))
            ctx["press"].assert_called_once_with("alt")
            ctx["fg"].assert_called_once_with(1000)
            ask_mock.assert_not_called()
            say_mock.assert_not_called()
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_zero_match_reports_not_found_without_asking(self):
        specs = [("Quarterly Planning", "chrome.exe")]
        with _mock_windows(specs), \
                patch.object(actions.speaker, "say") as say_mock, \
                patch.object(actions, "ask_user") as ask_mock:
            self.assertFalse(actions.activate_app_window("nosuchappwindow"))
            ask_mock.assert_not_called()
        with _mock_windows(specs), \
                patch.object(actions.speaker, "say") as say_mock:
            self.assertFalse(actions.do_open("fakeunknownbinary"))
            self.assertIn("Couldn't find fakeunknownbinary.", _say_texts(say_mock))

    def test_own_console_guard_skips_melody_terminal_unless_named(self):
        specs = [("C:\\melody - cmd.exe", "cmd.exe"), ("Quarterly Planning", "chrome.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say"):
            # Generic app search must never land on Melody's own console.
            self.assertTrue(actions.activate_app_window("chrome"))
            ctx["fg"].assert_called_once_with(1001)
            ctx["fg"].reset_mock()
            # Explicitly naming the terminal still focuses it.
            self.assertTrue(actions.activate_app_window("cmd"))
            ctx["fg"].assert_called_once_with(1000)

    def test_get_window_exe_name_uses_win32_plumbing(self):
        import sys
        fake_proc = MagicMock()
        fake_proc.GetWindowThreadProcessId.return_value = (11, 4242)
        fake_proc.GetModuleFileNameEx.return_value = "C:\\Program Files\\Google\\Chrome\\chrome.exe"
        fake_api = MagicMock()
        fake_api.OpenProcess.return_value = "HANDLE"
        with patch.dict(sys.modules, {"win32process": fake_proc, "win32api": fake_api}):
            self.assertEqual(actions._get_window_exe_name(777), "chrome.exe")
            fake_api.OpenProcess.assert_called_once()
            fake_api.CloseHandle.assert_called_once_with("HANDLE")


class MultiMatchDisambiguationTests(unittest.TestCase):
    ANTIGRAVITY = [
        ("main.py - Antigravity", "antigravity.exe"),
        ("server.py - Antigravity", "antigravity.exe"),
        ("notes.md - Antigravity", "antigravity.exe"),
        ("scratch.py - Antigravity", "antigravity.exe"),
    ]

    def setUp(self):
        _reset_pending()
        actions.SESSION.clear()
        self._jev_patch = patch("jev.route", return_value=None)
        self._jev_patch.start()

    def tearDown(self):
        self._jev_patch.stop()
        _reset_pending()
        actions.SESSION.clear()

    def test_multi_match_asks_with_numbered_titles_and_does_not_act(self):
        with _mock_windows(self.ANTIGRAVITY) as ctx, \
                patch.object(actions.speaker, "say") as say_mock:
            self.assertTrue(actions.do_open("antigravity"))
            # Asked exactly once (the numbered choice question via speaker).
            self.assertEqual(say_mock.call_count, 1)
            question = _say_texts(say_mock)[0]
            self.assertIn("1.", question)
            self.assertIn("main.py - Antigravity", question)
            self.assertIn("4.", question)
            # Did NOT focus anything and did NOT say "not found".
            ctx["show"].assert_not_called()
            ctx["fg"].assert_not_called()
            for t in _say_texts(say_mock):
                self.assertNotIn("Couldn't find", t)
            self.assertEqual(actions._PENDING_CONTEXT, "window_select")
            self.assertEqual(len(actions._PENDING_WINDOW_CHOICES), 4)

    def _reply_and_assert_focus(self, reply, expected_hwnd):
        with _mock_windows(self.ANTIGRAVITY) as ctx, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            actions.do_open("antigravity")
            self.assertEqual(actions._PENDING_CONTEXT, "window_select")
            self.assertTrue(actions.parse_and_run(reply))
            ctx["fg"].assert_called_once_with(expected_hwnd)
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_digit_selection_focuses_choice(self):
        self._reply_and_assert_focus("2", 1001)

    def test_number_word_selection_focuses_choice(self):
        self._reply_and_assert_focus("two", 1001)

    def test_ordinal_selection_focuses_choice(self):
        self._reply_and_assert_focus("second one", 1001)
        _reset_pending()
        self._reply_and_assert_focus("2nd", 1001)
        _reset_pending()
        self._reply_and_assert_focus("third", 1002)

    def test_hinglish_and_devanagari_selection(self):
        self._reply_and_assert_focus("dusra", 1001)
        _reset_pending()
        self._reply_and_assert_focus("pehla", 1000)
        _reset_pending()
        self._reply_and_assert_focus("दूसरा", 1001)
        _reset_pending()
        self._reply_and_assert_focus("पहला", 1000)

    def test_cancel_words_clear_pending_without_focusing(self):
        for reply in ("cancel", "never mind", "cancel karo", "रद्द करो"):
            with _mock_windows(self.ANTIGRAVITY) as ctx, \
                    patch.object(actions.speaker, "say") as say_mock, \
                    patch.object(actions, "_is_echo_or_loop", return_value=False):
                actions.do_open("antigravity")
                self.assertEqual(actions._PENDING_CONTEXT, "window_select")
                self.assertTrue(actions.parse_and_run(reply))
                ctx["fg"].assert_not_called()
                self.assertIsNone(actions._PENDING_CONTEXT)
                self.assertIn("Cancelled.", _say_texts(say_mock))
            _reset_pending()

    def test_expiry_ignores_stale_selection(self):
        with _mock_windows(self.ANTIGRAVITY) as ctx, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            actions.do_open("antigravity")
            self.assertEqual(actions._PENDING_CONTEXT, "window_select")
            actions._PENDING_TIME = actions.time.time() - 25.0
            actions.parse_and_run("2")
            ctx["fg"].assert_not_called()
            self.assertIsNone(actions._PENDING_CONTEXT)


class ExistingWindowRoutingTests(unittest.TestCase):
    def setUp(self):
        _reset_pending()
        actions.SESSION.clear()
        self._jev_patch = patch("jev.route", return_value=None)
        self._jev_patch.start()

    def tearDown(self):
        self._jev_patch.stop()
        _reset_pending()
        actions.SESSION.clear()

    def test_go_to_app_window_focuses_by_process(self):
        specs = [("Inbox", "chrome.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "try_brain") as brain_router, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("go to chrome window"))
            ctx["fg"].assert_called_once_with(1000)
            brain_router.assert_not_called()

    def test_existing_app_window_focuses_by_process(self):
        specs = [("Inbox", "chrome.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "try_brain") as brain_router, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("existing chrome window"))
            ctx["fg"].assert_called_once_with(1000)
            brain_router.assert_not_called()

    def test_hinglish_window_routing(self):
        specs = [("Inbox", "chrome.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("chrome window par jao"))
            ctx["fg"].assert_called_once_with(1000)

    def test_devanagari_window_routing(self):
        specs = [("Inbox", "chrome.exe")]
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("क्रोम विंडो पर जाओ"))
            ctx["fg"].assert_called_once_with(1000)

    def test_open_app_with_four_windows_asks_instead_of_acting(self):
        specs = MultiMatchDisambiguationTests.ANTIGRAVITY
        with _mock_windows(specs) as ctx, \
                patch.object(actions.speaker, "say") as say_mock, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("open antigravity"))
            ctx["fg"].assert_not_called()
            self.assertEqual(actions._PENDING_CONTEXT, "window_select")
            self.assertEqual(say_mock.call_count, 1)


if __name__ == "__main__":
    unittest.main()

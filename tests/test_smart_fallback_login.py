"""Hermetic unit tests for SMART NOT-FOUND + LOGIN FLOW FRAMEWORK.

No new dependencies, no live network/process/GUI. All browser/OCR/keys
are mocked. Follows tests/test_fast_path.py hermetic barrier conventions.
"""
import unittest
from unittest.mock import patch

import actions


_MODULE_PATCHERS = []


def setUpModule():
    def _block(target_name):
        def _guarded(*args, **kwargs):
            raise AssertionError(f"Hermetic test violation: {target_name} attempted without mock in unit tests!")
        return _guarded

    import actions as _a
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
        if hasattr(_a.pyautogui, method):
            _MODULE_PATCHERS.append(patch.object(_a.pyautogui, method, side_effect=_block(f"pyautogui.{method}")))
    _MODULE_PATCHERS.append(patch("time.sleep", return_value=None))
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


def _clear_pending():
    actions._PENDING_CONTEXT = None
    actions._PENDING_QUESTION = None
    actions._PENDING_TIME = 0.0
    actions._PENDING_APP = None
    actions._PENDING_LOGIN_SITE = None
    actions._PENDING_LOGIN_GOAL = None
    actions._PENDING_LOGIN_METHOD = None


class SmartNotFoundTests(unittest.TestCase):
    def setUp(self):
        _clear_pending()
        actions.SESSION.clear()
        self._jev = patch("jev.route", return_value=None)
        self._jev.start()

    def tearDown(self):
        try:
            self._jev.stop()
        except Exception:
            pass
        _clear_pending()
        actions.SESSION.clear()

    def test_not_found_asks_browser_fallback(self):
        with patch.object(actions, "activate_app_window", return_value=False), \
                patch.object(actions.speaker, "say"):
            res = actions.do_open("someunknownappxyz123")
            self.assertFalse(res)
            self.assertEqual(actions._PENDING_CONTEXT, "open_not_found_browser")
            self.assertEqual(actions._PENDING_APP, "someunknownappxyz123")
            # Question must offer browser fallback.
            q = (actions._PENDING_QUESTION or "").lower()
            self.assertIn("browser", q)

    def test_known_web_version_whatsapp(self):
        url = actions.get_browser_fallback_url("whatsapp")
        self.assertEqual(url, "https://web.whatsapp.com")
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_browser_search") as search:
            actions.do_browser_fallback_open("whatsapp")
            go.assert_called_once_with("https://web.whatsapp.com")
            search.assert_not_called()

    def test_generic_fallback_uses_web_search(self):
        self.assertIsNone(actions.get_browser_fallback_url("myfakecrm123zzz"))
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_browser_search") as search:
            actions.do_browser_fallback_open("myfakecrm123zzz")
            search.assert_called_once_with("myfakecrm123zzz")
            go.assert_not_called()

    def _seed_not_found(self, app="myfakecrm123zzz"):
        actions.SESSION.clear()
        actions._PENDING_CONTEXT = "open_not_found_browser"
        actions._PENDING_APP = app
        actions._PENDING_QUESTION = f"Should I open {app} in the browser?"
        actions._PENDING_TIME = actions.time.time()

    def test_not_found_yes_opens_known_url(self):
        self._seed_not_found(app="canva")
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_browser_search") as search, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("yes"))
            go.assert_called_once_with("https://www.canva.com")
            search.assert_not_called()
            self.assertIsNone(actions._PENDING_CONTEXT)
            self.assertIsNone(actions._PENDING_APP)

    def test_not_found_yes_generic_searches(self):
        self._seed_not_found(app="myfakecrm123zzz")
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_browser_search") as search, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("yes"))
            search.assert_called_once_with("myfakecrm123zzz")
            go.assert_not_called()
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_not_found_yes_trilingual(self):
        for yes_variant in ("yes", "haan", "हाँ", "haan kholo", "yes open it"):
            self._seed_not_found(app="myfakecrm123zzz")
            with patch.object(actions, "do_browser_search") as search, \
                    patch.object(actions, "do_browser_go"), \
                    patch.object(actions, "_is_echo_or_loop", return_value=False):
                self.assertTrue(actions.parse_and_run(yes_variant), msg=yes_variant)
                search.assert_called_once_with("myfakecrm123zzz")
                self.assertIsNone(actions._PENDING_CONTEXT)

    def test_not_found_no_cancels_silently(self):
        for no_variant in ("no", "nahi", "नहीं", "na", "no thanks"):
            self._seed_not_found(app="myfakecrm123zzz")
            with patch.object(actions, "do_browser_go") as go, \
                    patch.object(actions, "do_browser_search") as search, \
                    patch.object(actions.speaker, "say") as say, \
                    patch.object(actions, "_is_echo_or_loop", return_value=False):
                self.assertTrue(actions.parse_and_run(no_variant), msg=no_variant)
                go.assert_not_called()
                search.assert_not_called()
                # Silent cancel: no new speech.
                say.assert_not_called()
                self.assertIsNone(actions._PENDING_CONTEXT)
                self.assertIsNone(actions._PENDING_APP)

    def test_not_found_cancel_words(self):
        self._seed_not_found(app="myfakecrm123zzz")
        with patch.object(actions.speaker, "say") as say, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("cancel"))
            self.assertIsNone(actions._PENDING_CONTEXT)
            self.assertIsNone(actions._PENDING_APP)
            say.assert_called_with("Cancelled.")

    def test_not_found_expiry_20s(self):
        self._seed_not_found(app="myfakecrm123zzz")
        actions._PENDING_TIME = actions.time.time() - 25.0
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            actions.parse_and_run("notepad")
            opened.assert_called_once_with("notepad")
            self.assertIsNone(actions._PENDING_CONTEXT)
            self.assertIsNone(actions._PENDING_APP)

    def test_success_paths_unchanged(self):
        # Known app still opens without triggering fallback.
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch.object(actions.speaker, "say"):
            _clear_pending()
            self.assertTrue(actions.do_open("chrome"))
            self.assertIsNone(actions._PENDING_CONTEXT)
            self.assertIsNone(actions._PENDING_APP)


class LoginFrameworkTests(unittest.TestCase):
    def setUp(self):
        _clear_pending()
        actions.SESSION.clear()
        self._jev = patch("jev.route", return_value=None)
        self._jev.start()

    def tearDown(self):
        try:
            self._jev.stop()
        except Exception:
            pass
        _clear_pending()
        actions.SESSION.clear()

    def test_detect_login_wall_via_ocr_keywords(self):
        self.assertTrue(actions.is_login_wall_present("Please Sign in to continue"))
        self.assertTrue(actions.is_login_wall_present("Log in with your account"))
        self.assertTrue(actions.is_login_wall_present("LOGIN"))
        self.assertFalse(actions.is_login_wall_present("Welcome to your dashboard"))
        self.assertFalse(actions.is_login_wall_present(""))
        # Aliases
        self.assertTrue(actions.detect_login_wall("Sign in"))
        self.assertTrue(actions.check_login_wall("Log in"))

    def test_verify_login_landed_wall_gone(self):
        self.assertTrue(actions.verify_login_landed("Welcome back, your designs"))
        self.assertFalse(actions.verify_login_landed("Please Sign in to continue"))
        self.assertTrue(actions.is_logged_in("Dashboard loaded"))

    def test_resolve_login_method_trilingual(self):
        self.assertEqual(actions.resolve_login_method("Google"), "google")
        self.assertEqual(actions.resolve_login_method("continue with google"), "google")
        self.assertEqual(actions.resolve_login_method("गूगल से लॉगिन करो"), "google")
        self.assertEqual(actions.resolve_login_method("phone"), "phone")
        self.assertEqual(actions.resolve_login_method("mobile number se login karo"), "phone")
        self.assertEqual(actions.resolve_login_method("फ़ोन से"), "phone")
        self.assertEqual(actions.resolve_login_method("email"), "email")
        self.assertEqual(actions.resolve_login_method("my email se karo"), "email")
        self.assertEqual(actions.resolve_login_method("ईमेल से"), "email")
        self.assertIsNone(actions.resolve_login_method("carrier pigeon"))

    def test_login_detect_ask_flow(self):
        with patch.object(actions, "is_login_wall_present", return_value=True), \
                patch.object(actions.speaker, "say"):
            res = actions.handle_login_wall(site="canva", goal={"site": "canva"})
            self.assertFalse(res)
            self.assertEqual(actions._PENDING_CONTEXT, "login_method")
            self.assertEqual(actions._PENDING_LOGIN_SITE, "canva")
            q = (actions._PENDING_QUESTION or "").lower()
            self.assertIn("google", q)
            self.assertIn("phone", q)
            self.assertIn("email", q)

    def test_login_no_wall_continues(self):
        with patch.object(actions, "is_login_wall_present", return_value=False), \
                patch.object(actions.speaker, "say") as say:
            res = actions.handle_login_wall(site="canva")
            self.assertTrue(res)
            self.assertIsNone(actions._PENDING_CONTEXT)
            say.assert_not_called()

    def test_login_perform_google_click_submit(self):
        with patch.object(actions, "do_ocr_click", return_value=True) as click, \
                patch.object(actions, "do_type") as typ, \
                patch.object(actions, "do_press") as press:
            self.assertTrue(actions.perform_login_method("google", site="canva"))
            click.assert_called()
            # Google needs no identifier.
            typ.assert_not_called()
            press.assert_called_with("enter")

    def test_login_perform_email_types_identifier(self):
        with patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions, "do_type") as typ, \
                patch.object(actions, "do_press") as press:
            self.assertTrue(actions.perform_login_method("email", "user@example.com", site="canva"))
            typ.assert_called_once_with("user@example.com")
            press.assert_called_with("enter")

    def test_login_missing_credentials_asks_instead_of_stalling(self):
        with patch.object(actions, "do_ocr_click") as click, \
                patch.object(actions, "do_type") as typ, \
                patch.object(actions, "do_press") as press, \
                patch.object(actions.speaker, "say"):
            res = actions.perform_login_method("email", identifier=None, site="canva")
            self.assertFalse(res)
            click.assert_not_called()
            typ.assert_not_called()
            press.assert_not_called()
            self.assertEqual(actions._PENDING_CONTEXT, "login_identifier")
            self.assertEqual(actions._PENDING_LOGIN_METHOD, "email")

        _clear_pending()
        with patch.object(actions, "do_ocr_click") as click, \
                patch.object(actions, "do_type") as typ, \
                patch.object(actions, "do_press") as press, \
                patch.object(actions.speaker, "say"):
            res2 = actions.perform_login_method("phone", identifier="", site="canva")
            self.assertFalse(res2)
            click.assert_not_called()
            self.assertEqual(actions._PENDING_CONTEXT, "login_identifier")
            self.assertEqual(actions._PENDING_LOGIN_METHOD, "phone")

    def test_login_method_answer_google_performs_and_verifies(self):
        actions.SESSION.clear()
        actions._PENDING_CONTEXT = "login_method"
        actions._PENDING_LOGIN_SITE = "canva"
        actions._PENDING_LOGIN_GOAL = {"site": "canva", "url": "https://www.canva.com"}
        actions._PENDING_TIME = actions.time.time()
        with patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions, "do_press"), \
                patch.object(actions, "verify_login_landed", return_value=True), \
                patch.object(actions, "verify_and_resume_login", return_value=True) as resume, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("google"))
            resume.assert_called_once()
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_login_method_answer_phone_asks_identifier(self):
        actions.SESSION.clear()
        actions._PENDING_CONTEXT = "login_method"
        actions._PENDING_LOGIN_SITE = "canva"
        actions._PENDING_LOGIN_GOAL = {"site": "canva"}
        actions._PENDING_TIME = actions.time.time()
        with patch.object(actions.speaker, "say"), \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("phone"))
            self.assertEqual(actions._PENDING_CONTEXT, "login_identifier")
            self.assertEqual(actions._PENDING_LOGIN_METHOD, "phone")

    def test_login_identifier_answer_performs_and_resumes(self):
        actions.SESSION.clear()
        actions._PENDING_CONTEXT = "login_identifier"
        actions._PENDING_LOGIN_SITE = "canva"
        actions._PENDING_LOGIN_GOAL = {"site": "canva", "url": "https://www.canva.com"}
        actions._PENDING_LOGIN_METHOD = "email"
        actions._PENDING_TIME = actions.time.time()
        with patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions, "do_type") as typ, \
                patch.object(actions, "do_press"), \
                patch.object(actions, "verify_login_landed", return_value=True), \
                patch.object(actions, "verify_and_resume_login", return_value=True) as resume, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("user@example.com"))
            typ.assert_called_once_with("user@example.com")
            resume.assert_called_once()
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_login_trilingual_method_answers(self):
        for variant, expected in (
            ("google se login karo", "google"),
            ("गूगल से", "google"),
            ("phone se", "phone"),
            ("फ़ोन से", "phone"),
            ("email se", "email"),
            ("ईमेल से", "email"),
        ):
            actions.SESSION.clear()
            actions._PENDING_CONTEXT = "login_method"
            actions._PENDING_LOGIN_SITE = "canva"
            actions._PENDING_LOGIN_GOAL = {"site": "canva"}
            actions._PENDING_TIME = actions.time.time()
            with patch.object(actions, "do_ocr_click", return_value=True), \
                    patch.object(actions, "do_type"), \
                    patch.object(actions, "do_press"), \
                    patch.object(actions, "verify_login_landed", return_value=True), \
                    patch.object(actions, "verify_and_resume_login", return_value=True), \
                    patch.object(actions, "do_browser_go"), \
                    patch.object(actions.speaker, "say"), \
                    patch.object(actions, "_is_echo_or_loop", return_value=False):
                self.assertTrue(actions.parse_and_run(variant), msg=variant)
                if expected == "google":
                    self.assertIsNone(actions._PENDING_CONTEXT)
                else:
                    # phone/email -> awaiting identifier
                    self.assertEqual(actions._PENDING_CONTEXT, "login_identifier")
            _clear_pending()

    def test_canva_instance_already_logged_in(self):
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "is_login_wall_present", return_value=False), \
                patch.object(actions.speaker, "say"):
            self.assertTrue(actions.do_canva_login())
            go.assert_called_once_with("https://www.canva.com")
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_canva_instance_wall_asks_method(self):
        with patch.object(actions, "do_browser_go"), \
                patch.object(actions, "is_login_wall_present", return_value=True), \
                patch.object(actions.speaker, "say"):
            res = actions.do_canva_login()
            self.assertFalse(res)
            self.assertEqual(actions._PENDING_CONTEXT, "login_method")
            self.assertEqual(actions._PENDING_LOGIN_SITE, "canva")

    def test_canva_voice_intents_trilingual(self):
        for phrase in (
            "login to canva",
            "canva me login karo",
            "कैनवा में लॉगिन करो",
        ):
            with patch.object(actions, "do_canva_login", return_value=True) as canva_mock, \
                    patch.object(actions, "_is_echo_or_loop", return_value=False):
                self.assertTrue(actions.try_fast_local_intent(phrase), msg=phrase)
                canva_mock.assert_called_once_with()


class OperatorsLoginGoalTests(unittest.TestCase):
    def setUp(self):
        _clear_pending()

    def tearDown(self):
        _clear_pending()

    def test_run_goal_with_login_success_no_wall(self):
        import operators
        goal = {"name": "demo", "steps": [{"scope": "web", "op": "goto", "target": "x.com"}]}
        with patch.object(operators, "run_goal", return_value={"ok": True, "done": 1, "total": 1, "failed_step": None}), \
                patch.object(operators, "detect_login_wall", return_value=False):
            res = operators.run_goal_with_login(goal, site="canva")
            self.assertTrue(res["ok"])
            self.assertNotIn("login_wall", res)

    def test_run_goal_with_login_detects_wall(self):
        import operators
        goal = {"name": "canva", "steps": [{"scope": "web", "op": "goto", "target": "https://www.canva.com"}]}
        with patch.object(operators, "run_goal", return_value={"ok": True, "done": 1, "total": 1, "failed_step": None}), \
                patch.object(operators, "detect_login_wall", return_value=True), \
                patch.object(actions, "handle_login_wall", return_value=False) as handle:
            res = operators.run_goal_with_login(goal, site="canva")
            self.assertFalse(res["ok"])
            self.assertTrue(res.get("login_wall"))
            handle.assert_called_once()


if __name__ == "__main__":
    unittest.main()

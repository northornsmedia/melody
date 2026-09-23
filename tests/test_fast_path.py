import os
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock

import actions
import brain


_MODULE_PATCHERS = []


def setUpModule():
    # Strict hermetic barrier: block any live network, process spawn, shell, TTS, and GUI automation in unit tests.
    def _block(target_name):
        def _guarded(*args, **kwargs):
            raise AssertionError(f"Hermetic test violation: {target_name} attempted without mock in unit tests!")
        return _guarded

    # 1. Block live HTTP/network requests
    _MODULE_PATCHERS.append(patch("urllib.request.urlopen", side_effect=_block("urllib.request.urlopen")))

    # 2. Block process spawns and shell commands
    _MODULE_PATCHERS.append(patch("subprocess.Popen", side_effect=_block("subprocess.Popen")))
    _MODULE_PATCHERS.append(patch("subprocess.run", side_effect=_block("subprocess.run")))
    _MODULE_PATCHERS.append(patch("subprocess.call", side_effect=_block("subprocess.call")))
    _MODULE_PATCHERS.append(patch("os.system", side_effect=_block("os.system")))
    _MODULE_PATCHERS.append(patch("os.startfile", side_effect=_block("os.startfile"), create=True))

    # 3. Block text-to-speech audio synthesis (avoids audio device hang & pyttsx3 runAndWait thread)
    _MODULE_PATCHERS.append(patch("speaker.say", side_effect=_block("speaker.say")))

    # 4. Block browser automation / web navigation
    _MODULE_PATCHERS.append(patch("webbrowser.open", side_effect=_block("webbrowser.open")))

    # 5. Block pyautogui OS mouse and keyboard automation
    pyautogui_methods = [
        "click", "doubleClick", "tripleClick", "rightClick", "middleClick",
        "mouseDown", "mouseUp", "moveTo", "move", "moveRel", "dragTo", "dragRel",
        "press", "keyDown", "keyUp", "hotkey", "typewrite", "write", "scroll", "screenshot"
    ]
    for method in pyautogui_methods:
        if hasattr(actions.pyautogui, method):
            _MODULE_PATCHERS.append(patch.object(actions.pyautogui, method, side_effect=_block(f"pyautogui.{method}")))

    # 6. Mock clocks / time.sleep: eliminate artificial delays in unit tests
    _MODULE_PATCHERS.append(patch("time.sleep", return_value=None))

    # 7. Block telemetry writes outside temp dirs (barrier extended to ~/.melody_traces)
    trace_dir = os.path.abspath(os.path.expanduser("~/.melody_traces"))
    orig_open = open
    def _guarded_open(file, *args, **kwargs):
        try:
            if isinstance(file, (str, bytes, os.PathLike)):
                abs_f = os.path.abspath(os.path.expanduser(str(file)))
                if abs_f.startswith(trace_dir):
                    raise AssertionError(f"Hermetic test violation: telemetry trace file write attempted outside temp dir: {abs_f}")
        except AssertionError:
            raise
        except Exception:
            pass
        return orig_open(file, *args, **kwargs)

    _MODULE_PATCHERS.append(patch("builtins.open", side_effect=_guarded_open))

    # 8. Block sounddevice live audio streams / recording hardware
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

    # 9. Block focus-reading OS primitives (prevents live desktop state leaks into unit tests)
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
    # Teardown sweep for any lingering stray live-test processes
    try:
        import subprocess
        subprocess.run(
            ["taskkill", "/f", "/im", "notepad.exe", "/im", "calc.exe"],
            capture_output=True,
            timeout=2,
        )
    except Exception:
        pass


class AppResolutionTests(unittest.TestCase):
    def test_exact_and_normalized_app_lookup(self):
        self.assertEqual(actions.resolve_app_name("chrome"), "chrome")
        self.assertEqual(actions.resolve_app_name("Ch-ro me"), "chrome")

    def test_fuzzy_lookup_is_cached(self):
        actions._APP_FUZZY_CACHE.pop("chorme", None)
        self.assertEqual(actions.resolve_app_name("chorme", fuzzy=True), "chrome")
        self.assertIn("chorme", actions._APP_FUZZY_CACHE)


class FastIntentTests(unittest.TestCase):
    def setUp(self):
        self._jev_patch = patch("jev.route", return_value=None)
        self._jev_patch.start()

    def tearDown(self):
        self._jev_patch.stop()
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def test_natural_open_stays_local(self):
        with patch.object(actions, "do_open") as opened:
            self.assertTrue(actions.try_fast_local_intent("bring up chrome"))
            opened.assert_called_once_with("chrome")

    def test_natural_search_stays_local(self):
        with patch.object(actions, "do_browser_search") as searched:
            self.assertTrue(actions.try_fast_local_intent("look up fast laptops"))
            searched.assert_called_once_with("fast laptops")

    def test_natural_dictation_preserves_case(self):
        with patch.object(actions, "do_type") as typed:
            self.assertTrue(actions.try_fast_local_intent(
                "write this down hello world", "Write this down: Hello WORLD!"
            ))
            typed.assert_called_once_with("Hello WORLD!")

    def test_macro_executes_without_router(self):
        with patch.object(actions, "run_brain_actions", return_value=True) as run:
            self.assertTrue(actions.try_macro("start coding"))
            run.assert_called_once_with(actions.MACROS["start coding"])

    def test_parser_uses_fast_path_before_network(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "try_brain") as brain_router, \
                patch.object(actions, "try_jev_router") as jev_router, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("bring up chrome"))
            opened.assert_called_once_with("chrome")
            brain_router.assert_not_called()
            jev_router.assert_not_called()

    def test_fullscreen_phrase_stays_local(self):
        with patch.object(actions.pyautogui, "press") as pressed, \
                patch.object(actions, "try_brain") as brain_router, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("make this window full screen"))
            pressed.assert_called_once_with("f11")
            brain_router.assert_not_called()

    def test_misheard_play_command_opens_youtube_search(self):
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("PUC boyfriend song"))
            self.assertIn("youtube.com/results?search_query=boyfriend+song", go.call_args.args[0])

    def test_incomplete_open_asks_locally(self):
        with patch.object(actions, "ask_user") as ask, \
                patch.object(actions, "try_brain") as brain_router, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("open"))
            ask.assert_called_once()
            brain_router.assert_not_called()

    def test_melody_open_slack_launches_slack(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("melody open slack"))
            opened.assert_called_once_with("slack")

    def test_melody_open_slack_with_punctuation_and_caps(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("Melody, open Slack."))
            opened.assert_called_once_with("slack")

    def test_do_open_strips_leading_action_verbs(self):
        with patch.object(actions.speaker, "say"), \
                patch.object(actions, "activate_app_window", return_value=False), \
                patch.object(actions.os, "startfile") as startfile:
            actions.do_open("open slack")
            startfile.assert_called_once_with("slack:")

    def test_pending_open_target_with_verb_response(self):
        actions._PENDING_CONTEXT = "open_target"
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("open slack"))
            opened.assert_called_once_with("slack")

    def test_clean_speech_wake_words_and_punctuation(self):
        self.assertEqual(actions.clean_speech("melody open slack"), "open slack")
        self.assertEqual(actions.clean_speech("Melody, open Slack."), "open slack")
        self.assertEqual(actions.clean_speech("hey melody: open slack"), "open slack")
        self.assertEqual(actions.clean_speech("melanie, please open slack"), "open slack")
        self.assertEqual(actions.clean_speech("melody can you open slack"), "open slack")


class ExecutionSpeedTests(unittest.TestCase):
    def test_action_runner_has_no_unconditional_sleep(self):
        with patch.object(actions, "do_say"), patch.object(actions.time, "sleep") as sleep:
            self.assertTrue(actions.run_brain_actions([{"do": "say", "text": "done"}]))
            sleep.assert_not_called()

    def test_window_wait_returns_as_soon_as_found(self):
        with patch.object(actions, "activate_app_window", return_value=True) as activate, \
                patch.object(actions.time, "sleep") as sleep:
            self.assertTrue(actions.do_wait_window("chrome", timeout=2.5))
            activate.assert_called_once_with("chrome")
            sleep.assert_not_called()

    def test_remote_intent_router_is_enabled_but_skips_without_configuration(self):
        self.assertTrue(actions.CONFIG["jev"]["enabled"])
        with patch("jev.is_configured", return_value=False) as configured, \
                patch("jev.route") as route:
            self.assertIsNone(actions.try_jev_router("an unknown command"))
            configured.assert_called_once()
            route.assert_not_called()

    def test_failed_window_wait_stops_plan_before_false_success(self):
        plan = [
            {"do": "open", "app": "spotify"},
            {"do": "wait_window", "title": "spotify", "timeout": 0.1},
            {"do": "say", "text": "Spotify is playing"},
        ]
        with patch.object(actions, "do_open"), \
                patch.object(actions, "do_wait_window", return_value=False), \
                patch.object(actions, "do_say") as say:
            self.assertTrue(actions.run_brain_actions(plan))
            say.assert_not_called()


class PlanCacheTests(unittest.TestCase):
    def test_vertex_is_the_only_gateway_provider(self):
        self.assertEqual(brain.get_gateway_providers(), ["vertex"])

    def test_plan_cache_round_trip(self):
        old_path = brain.CACHE_PATH
        old_cache = brain._PLAN_CACHE
        try:
            with tempfile.TemporaryDirectory() as directory:
                brain.CACHE_PATH = os.path.join(directory, "plans.json")
                brain._PLAN_CACHE = None
                expected = [{"do": "open", "app": "chrome"}]
                brain.cache_actions("  Open   Chrome  ", expected)
                brain._PLAN_CACHE = None
                actual = brain.get_cached_actions("open chrome")
                self.assertEqual(actual, expected)
        finally:
            brain.CACHE_PATH = old_path
            brain._PLAN_CACHE = old_cache

    def test_dynamic_answers_are_not_cached(self):
        old_path = brain.CACHE_PATH
        old_cache = brain._PLAN_CACHE
        try:
            with tempfile.TemporaryDirectory() as directory:
                brain.CACHE_PATH = os.path.join(directory, "plans.json")
                brain._PLAN_CACHE = None
                brain.cache_actions("what time is it", [{"do": "answer", "text": "now"}])
                self.assertIsNone(brain.get_cached_actions("what time is it"))
        finally:
            brain.CACHE_PATH = old_path
            brain._PLAN_CACHE = old_cache

    def test_invalid_action_is_not_cached(self):
        old_path = brain.CACHE_PATH
        old_cache = brain._PLAN_CACHE
        try:
            with tempfile.TemporaryDirectory() as directory:
                brain.CACHE_PATH = os.path.join(directory, "plans.json")
                brain._PLAN_CACHE = None
                brain.cache_actions("bad plan", [{"do": "not-a-real-action"}])
                self.assertIsNone(brain.get_cached_actions("bad plan"))
        finally:
            brain.CACHE_PATH = old_path
            brain._PLAN_CACHE = old_cache


class AssistantIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self._jev_patch = patch("jev.route", return_value=None)
        self._jev_patch.start()

    def tearDown(self):
        self._jev_patch.stop()
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def test_slack_chat_phrase_reaches_brain_and_executes(self):
        with patch.object(actions, "try_brain", return_value=True) as brain_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("now open chat of aman mishra"))
            brain_patch.assert_called_once()

    def test_already_opened_app_reaches_brain_and_switches(self):
        with patch.object(actions, "try_brain", return_value=True) as brain_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("open the chrome which is already opened"))
            brain_patch.assert_called_once()

    def test_do_open_brings_existing_window_forward(self):
        with patch.object(actions, "activate_app_window", return_value=True) as activate_patch, \
                patch.object(actions.speaker, "say") as say_patch, \
                patch.object(actions.subprocess, "Popen") as popen_patch:
            self.assertTrue(actions.do_open("chrome"))
            activate_patch.assert_called_with("chrome")
            say_patch.assert_called_with("Switching to chrome")
            popen_patch.assert_not_called()

    def test_play_song_speaks_and_calls_browser_go(self):
        with patch.object(actions, "do_browser_go") as go_patch, \
                patch.object(actions.speaker, "say") as say_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("play starboy"))
            say_patch.assert_called_with("Playing starboy on YouTube")
            self.assertIn("starboy", go_patch.call_args.args[0])

    def test_conversational_answer_speaks_aloud(self):
        with patch.object(actions.speaker, "say") as say_patch:
            self.assertTrue(actions.run_brain_actions([{"do": "answer", "text": "I am doing great!"}]))
            say_patch.assert_called_once_with("I am doing great!")

    def test_clear_memory_phrase_resets_history(self):
        brain.add_history("user", "remember this")
        self.assertTrue(len(brain.get_history()) > 0)
        with patch.object(actions.speaker, "say") as say_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("clear memory"))
            say_patch.assert_called_once_with("Memory cleared. What's next?")
            self.assertEqual(len(brain.get_history()), 0)

    def test_python_exec_runs_code(self):
        with patch("builtins.print") as print_patch:
            self.assertTrue(actions.do_python_exec("x = 5 + 5"))

    def test_excel_action_dispatch(self):
        with patch.object(actions, "do_excel", return_value=True) as excel_patch:
            self.assertTrue(actions.run_brain_actions([{"do": "excel", "op": "set_cells", "cells": {"A1": "Revenue"}}]))
            excel_patch.assert_called_once()


class BuildPhaseTests(unittest.TestCase):
    def setUp(self):
        self._jev_patch = patch("jev.route", return_value=None)
        self._jev_patch.start()

    def tearDown(self):
        self._jev_patch.stop()
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def test_composition_request_bypasses_offline_type_to_brain(self):
        with patch.object(actions, "do_type") as typed, \
                patch.object(actions, "try_brain", return_value=True) as brain_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("write an email saying happy birthday"))
            typed.assert_not_called()
            brain_patch.assert_called_once()

    def test_pure_dictation_stays_on_offline_type_path(self):
        with patch.object(actions, "do_type") as typed, \
                patch.object(actions, "try_brain") as brain_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("type hello world"))
            typed.assert_called_once_with("hello world")
            brain_patch.assert_not_called()

    def test_shell_regex_executes_only_command_shaped_tails(self):
        with patch.object(actions, "do_shell") as shell_patch, \
                patch.object(actions, "try_brain") as brain_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            # Command shaped: ping
            actions.parse_and_run("run ping 8.8.8.8")
            shell_patch.assert_called_with("ping 8.8.8.8")

            # Command shaped: ipconfig
            actions.parse_and_run("run ipconfig")
            shell_patch.assert_called_with("ipconfig")

            # Explicit shell keyword
            actions.parse_and_run("terminal git status")
            shell_patch.assert_called_with("git status")

            shell_patch.reset_mock()
            # Non-command noun phrase: "run a marathon" must fall through and never call do_shell!
            actions.parse_and_run("run a marathon")
            shell_patch.assert_not_called()

    def test_whole_word_matching_in_compound_goal(self):
        # "play" inside "display" must not trigger compound goal
        self.assertFalse(actions.is_compound_goal("open notepad and display settings"))
        with patch.object(actions, "do_open") as open_patch, \
                patch.object(actions, "try_brain") as brain_patch, \
                patch.object(actions, "try_jev_router") as jev_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("open notepad and display settings"))
            brain_patch.assert_not_called()
            jev_patch.assert_not_called()
            self.assertEqual(open_patch.call_count, 2)

    def test_jev_triage_ordering(self):
        # 1. High confidence open executes locally
        with patch("jev.is_configured", return_value=True), \
                patch("jev.route", return_value=("open", 0.95, 0.0)), \
                patch.object(actions, "do_open") as open_patch:
            self.assertTrue(actions.try_jev_router("open notepad"))
            open_patch.assert_called_once_with("notepad")

        # 2. Low confidence falls through to Gemini (returns None)
        with patch("jev.is_configured", return_value=True), \
                patch("jev.route", return_value=("open", 0.35, 0.0)):
            self.assertIsNone(actions.try_jev_router("open something ambiguous"))

        # 3. Answer intent falls through to Gemini (returns None)
        with patch("jev.is_configured", return_value=True), \
                patch("jev.route", return_value=("answer", 0.92, 0.0)):
            self.assertIsNone(actions.try_jev_router("what is the weather"))

        # 4. Jev failure falls through to Gemini without failing command
        with patch("jev.is_configured", return_value=True), \
                patch("jev.route", side_effect=Exception("network timeout")):
            self.assertIsNone(actions.try_jev_router("any command"))

    def test_pending_question_expiry_and_cancel_words(self):
        with patch.object(actions.speaker, "say"):
            actions.ask_user("Which Chrome profile?", context="chrome_profile")
        self.assertEqual(actions._PENDING_CONTEXT, "chrome_profile")

        # Cancel word clears context
        with patch.object(actions.speaker, "say") as say_patch:
            self.assertTrue(actions.parse_and_run("cancel"))
            self.assertIsNone(actions._PENDING_CONTEXT)
            say_patch.assert_called_with("Cancelled.")

        # Stale context after 20s expires
        with patch.object(actions.speaker, "say"):
            actions.ask_user("Which Chrome profile?", context="chrome_profile")
        actions._PENDING_TIME = actions.time.time() - 25.0  # 25 seconds ago
        with patch.object(actions, "do_chrome_profile") as chrome_patch, \
                patch.object(actions, "do_open") as open_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            actions.parse_and_run("notepad")
            chrome_patch.assert_not_called()
            open_patch.assert_called_once_with("notepad")
            self.assertIsNone(actions._PENDING_CONTEXT)

    def test_loop_guard_allows_rapid_repeats(self):
        with patch.object(actions, "do_scroll") as scroll_patch, \
                patch.object(actions.speaker, "say") as say_patch:
            # Repeating "scroll down" 3 times must execute 3 times
            for _ in range(3):
                self.assertTrue(actions.parse_and_run("scroll down"))
            self.assertEqual(scroll_patch.call_count, 3)
            say_patch.assert_not_called()

    def test_clipboard_restore_in_do_type(self):
        with patch.object(actions.pyperclip, "paste", return_value="PREVIOUS_CLIPBOARD_TEXT"), \
                patch.object(actions.pyperclip, "copy") as copy_patch, \
                patch.object(actions.pyautogui, "hotkey"):
            actions.do_type("A long sentence that triggers clipboard paste workflow.")
            # Verify old clipboard is restored
            copy_patch.assert_called_with("PREVIOUS_CLIPBOARD_TEXT")

    def test_plan_cache_ttl_expiration(self):
        old_path = brain.CACHE_PATH
        old_cache = brain._PLAN_CACHE
        try:
            with tempfile.TemporaryDirectory() as directory:
                brain.CACHE_PATH = os.path.join(directory, "plans.json")
                brain._PLAN_CACHE = None
                brain.cache_actions("open test app", [{"do": "open", "app": "test"}])
                # Manually age the cached entry past TTL (e.g. 8 days)
                brain._load_cache()["open test app"]["saved_at"] = actions.time.time() - (86400 * 8)
                self.assertIsNone(brain.get_cached_actions("open test app"))
        finally:
            brain.CACHE_PATH = old_path
            brain._PLAN_CACHE = old_cache


class HinglishIntentTests(unittest.TestCase):
    def setUp(self):
        self._jev_patch = patch("jev.route", return_value=None)
        self._jev_patch.start()

    def tearDown(self):
        self._jev_patch.stop()
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def test_hinglish_open_app_stays_local(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("chrome kholo"))
            opened.assert_called_with("chrome")

            self.assertTrue(actions.parse_and_run("notepad open karo"))
            opened.assert_called_with("notepad")

            self.assertTrue(actions.parse_and_run("calculator chalu karo"))
            opened.assert_called_with("calculator")

    def test_hinglish_close_app_stays_local(self):
        with patch.object(actions, "do_kill") as kill_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("chrome band karo"))
            kill_patch.assert_called_with("chrome")

            self.assertTrue(actions.parse_and_run("notepad hatao"))
            kill_patch.assert_called_with("notepad")

    def test_hinglish_media_controls_stay_local(self):
        with patch.object(actions, "do_system") as sys_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("gaana chalao"))
            sys_patch.assert_called_with("play_pause")

            self.assertTrue(actions.parse_and_run("song bajao"))
            sys_patch.assert_called_with("play_pause")

            self.assertTrue(actions.parse_and_run("volume badhao"))
            sys_patch.assert_called_with("vol_up")

            self.assertTrue(actions.parse_and_run("awaaz kam karo"))
            sys_patch.assert_called_with("vol_down")

            self.assertTrue(actions.parse_and_run("awaaz band karo"))
            sys_patch.assert_called_with("mute")

    def test_suno_melody_wake_word_and_conversational_prefixes(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("suno melody, chrome kholo"))
            opened.assert_called_with("chrome")

            self.assertTrue(actions.parse_and_run("arre melody, kripya notepad kholo"))
            opened.assert_called_with("notepad")

    def test_devanagari_open_app_stays_local(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("क्रोम खोलो"))
            opened.assert_called_with("chrome")

            self.assertTrue(actions.parse_and_run("नोटपैड खोलिए"))
            opened.assert_called_with("notepad")

    def test_devanagari_close_app_stays_local(self):
        with patch.object(actions, "do_kill") as kill_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("क्रोम बंद करो"))
            kill_patch.assert_called_with("chrome")

            self.assertTrue(actions.parse_and_run("नोटपैड हटाओ"))
            kill_patch.assert_called_with("notepad")

    def test_devanagari_media_and_volume_controls(self):
        with patch.object(actions, "do_system") as sys_patch, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("गाना चलाओ"))
            sys_patch.assert_called_with("play_pause")

            self.assertTrue(actions.parse_and_run("आवाज़ बढ़ाओ"))
            sys_patch.assert_called_with("vol_up")

            self.assertTrue(actions.parse_and_run("आवाज़ कम करो"))
            sys_patch.assert_called_with("vol_down")

            self.assertTrue(actions.parse_and_run("आवाज़ बंद करो"))
            sys_patch.assert_called_with("mute")


class NativeOcrTests(unittest.TestCase):
    def test_ocr_copy_stays_local_and_hermetic(self):
        with patch.object(actions, "do_ocr_copy", return_value=True) as ocr_copy, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("copy screen text"))
            ocr_copy.assert_called_once()

            self.assertTrue(actions.parse_and_run("read screen"))
            self.assertEqual(ocr_copy.call_count, 2)

            self.assertTrue(actions.parse_and_run("screen text copy karo"))
            self.assertEqual(ocr_copy.call_count, 3)

            self.assertTrue(actions.parse_and_run("स्क्रीन टेक्स्ट कॉपी करो"))
            self.assertEqual(ocr_copy.call_count, 4)

    def test_ocr_click_stays_local_and_hermetic(self):
        with patch.object(actions, "do_ocr_click", return_value=True) as ocr_click, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("click where it says Submit"))
            ocr_click.assert_called_with("submit")

            self.assertTrue(actions.parse_and_run("Downloads par click karo"))
            ocr_click.assert_called_with("downloads")

            self.assertTrue(actions.parse_and_run("लॉगिन पर क्लिक करो"))
            ocr_click.assert_called_with("लॉगिन")

    def test_do_ocr_copy_logic(self):
        with patch("win_ocr.grab_screen_and_ocr", return_value={"text": "Hello World Sample OCR"}), \
                patch("pyperclip.copy") as p_copy, \
                patch("speaker.say"):
            self.assertTrue(actions.do_ocr_copy())
            p_copy.assert_called_once_with("Hello World Sample OCR")

    def test_do_ocr_click_logic(self):
        with patch("win_ocr.find_text_on_screen", return_value={"x": 500, "y": 300, "matched": "Submit"}), \
                patch("pyautogui.click") as p_click, \
                patch("speaker.say"):
            self.assertTrue(actions.do_ocr_click("Submit"))
            p_click.assert_called_once_with(500, 300)


class GeminiVisionTests(unittest.TestCase):
    def test_gemini_ocr_copy_intent_routing(self):
        with patch.object(actions, "do_gemini_ocr_copy", return_value=True) as gemini_copy, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("copy screen text with gemini"))
            gemini_copy.assert_called_once()

            self.assertTrue(actions.parse_and_run("gemini se screen copy karo"))
            self.assertEqual(gemini_copy.call_count, 2)

            self.assertTrue(actions.parse_and_run("जेमिनी से स्क्रीन कॉपी करो"))
            self.assertEqual(gemini_copy.call_count, 3)

    def test_gemini_screen_qa_intent_routing(self):
        with patch.object(actions, "do_gemini_screen_qa", return_value=True) as gemini_qa, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("what is on my screen"))
            gemini_qa.assert_called_once()

            self.assertTrue(actions.parse_and_run("explain this error"))
            self.assertEqual(gemini_qa.call_count, 2)

            self.assertTrue(actions.parse_and_run("screen par kya hai"))
            self.assertEqual(gemini_qa.call_count, 3)

            self.assertTrue(actions.parse_and_run("स्क्रीन पर क्या है"))
            self.assertEqual(gemini_qa.call_count, 4)

    def test_gemini_screen_click_intent_routing(self):
        with patch.object(actions, "do_gemini_screen_click", return_value=True) as gemini_click, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("click the second video on screen"))
            gemini_click.assert_called_with("the second video card or thumbnail on screen")

            self.assertTrue(actions.parse_and_run("screen par dusra video chalao"))
            gemini_click.assert_called_with("dusra video")

            self.assertTrue(actions.parse_and_run("स्क्रीन पर दूसरा वीडियो चलाओ"))
            gemini_click.assert_called_with("दूसरा video")

    def test_do_gemini_ocr_copy_logic(self):
        with patch("brain.gemini_screen_ocr", return_value="Gemini Recognized Screen Text"), \
                patch("pyperclip.copy") as p_copy, \
                patch("speaker.say"):
            self.assertTrue(actions.do_gemini_ocr_copy())
            p_copy.assert_called_once_with("Gemini Recognized Screen Text")

    def test_do_gemini_screen_qa_logic(self):
        with patch("brain.gemini_screen_qa", return_value="You have YouTube open with music.") as qa_mock, \
                patch("speaker.say") as say_mock:
            self.assertTrue(actions.do_gemini_screen_qa("What is open?"))
            qa_mock.assert_called_once_with("What is open?")
            say_mock.assert_called_with("You have YouTube open with music.")

    def test_do_gemini_screen_click_logic(self):
        with patch("brain.gemini_screen_locate", return_value={"x": 450, "y": 620, "description": "Second Video"}), \
                patch("pyautogui.click") as p_click, \
                patch("speaker.say"):
            self.assertTrue(actions.do_gemini_screen_click("second video"))
            p_click.assert_called_once_with(450, 620)

    def test_brain_run_actions_vision_dispatch(self):
        with patch.object(actions, "do_gemini_ocr_copy", return_value=True) as mock_ocr, \
                patch.object(actions, "do_gemini_screen_qa", return_value=True) as mock_qa, \
                patch.object(actions, "do_gemini_screen_click", return_value=True) as mock_click:
            # 1. OCR action dispatch
            self.assertTrue(actions.run_brain_actions([{"do": "ocr", "engine": "gemini", "op": "copy"}]))
            mock_ocr.assert_called_once()

            # 2. Vision QA action dispatch
            self.assertTrue(actions.run_brain_actions([{"do": "gemini_vision", "prompt": "what is this" }]))
            mock_qa.assert_called_once_with("what is this")

            # 3. Vision click action dispatch
            self.assertTrue(actions.run_brain_actions([{"do": "gemini_vision", "op": "click", "target": "second video"}]))
            mock_click.assert_called_once_with("second video")

    def test_gemini_screen_locate_coordinate_projection_on_4k(self):
        import brain
        from PIL import Image
        img_4k = Image.new("RGB", (3840, 2160))
        # 1. Standard 4K preserves 1:1 coordinates (no downscaling distortion)
        with patch.object(brain, "call_gemini_vision", return_value='```json\n{"x": 2800, "y": 1600, "description": "Retry Button"}\n```'):
            res = brain.gemini_screen_locate("Retry Button", image=img_4k)
            self.assertIsNotNone(res)
            self.assertEqual(res["x"], 2800)
            self.assertEqual(res["y"], 1600)
            self.assertEqual(res["description"], "Retry Button")

        # 2. Extreme multi-monitor / ultra-wide screen (>3840px) scales and projects back
        img_wide = Image.new("RGB", (7680, 2160))
        with patch.object(brain, "call_gemini_vision", return_value='```json\n{"x": 1920, "y": 540, "description": "Wide Target"}\n```'):
            res_wide = brain.gemini_screen_locate("Wide Target", image=img_wide)
            self.assertIsNotNone(res_wide)
            # 7680 scaled to 3840 -> scale factor 2.0 -> 1920 * 2 = 3840
            self.assertEqual(res_wide["x"], 3840)
            self.assertEqual(res_wide["y"], 1080)
            self.assertEqual(res_wide["description"], "Wide Target")


    def test_post_gateway_provider_capacity_fallback(self):
        import brain
        import urllib.error
        import io
        err_fp = io.BytesIO(b'{"error":{"message":"The request limited providers for this model and they are currently at capacity. Providers considered: vertex."}}')
        http_429 = urllib.error.HTTPError("https://ai-gateway.vercel.sh/v1/chat/completions", 429, "Too Many Requests", {}, err_fp)
        success_resp = io.BytesIO(b'{"choices":[{"message":{"content":"fallback success"}}]}')

        with patch("urllib.request.urlopen", side_effect=[http_429, success_resp]), \
                patch("time.sleep"):
            body_dict = {"model": "google/gemini-2.5-flash", "providerOptions": {"gateway": {"only": ["vertex"]}}}
            res = brain._post_gateway_chat(body_dict, "dummy_key")
            self.assertIsNotNone(res)
            self.assertEqual(res["choices"][0]["message"]["content"], "fallback success")
            self.assertNotIn("providerOptions", body_dict)


class VideoEditorTests(unittest.TestCase):
    """Hermetic tests for Adobe Premiere and DaVinci Resolve shortcuts & universal LUT generation."""

    def test_get_active_editor_detection(self):
        import video_editor
        import sys
        
        # Test Premiere detection
        mock_win32gui = MagicMock()
        mock_win32gui.GetForegroundWindow.return_value = 12345
        mock_win32gui.GetWindowText.return_value = "Adobe Premiere Pro 2024 - Commercial.prproj"
        with patch.dict(sys.modules, {"win32gui": mock_win32gui}):
            self.assertEqual(video_editor.get_active_editor(), "premiere")

        # Test DaVinci Resolve detection
        mock_win32gui.GetWindowText.return_value = "DaVinci Resolve Studio 18.6 - Timeline_1"
        with patch.dict(sys.modules, {"win32gui": mock_win32gui}):
            self.assertEqual(video_editor.get_active_editor(), "davinci")

        # Test other app
        mock_win32gui.GetWindowText.return_value = "Google Chrome"
        with patch.dict(sys.modules, {"win32gui": mock_win32gui}):
            self.assertIsNone(video_editor.get_active_editor())

    def test_focus_guard_blocks_blind_firing(self):
        import video_editor
        with patch("video_editor.get_active_editor", return_value=None), \
                patch("video_editor.focus_editor", return_value=False), \
                patch("pyautogui.hotkey") as mock_hotkey, \
                patch("speaker.say"):
            # When not in focus, hotkeys must NEVER fire
            self.assertFalse(video_editor.cut_clip())
            self.assertFalse(video_editor.auto_balance_clip())
            self.assertFalse(video_editor.davinci_switch_page("color"))
            self.assertFalse(video_editor.revert_grade())
            mock_hotkey.assert_not_called()

    def test_cut_clip_context_awareness(self):
        import video_editor
        with patch("pyautogui.hotkey") as mock_hotkey, patch("speaker.say"):
            # Premiere context: Ctrl+K
            with patch("video_editor.ensure_editor_focus", return_value="premiere"):
                self.assertTrue(video_editor.cut_clip(editor="premiere"))
                mock_hotkey.assert_called_with("ctrl", "k")

            # DaVinci context: Ctrl+B
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                self.assertTrue(video_editor.cut_clip(editor="davinci"))
                mock_hotkey.assert_called_with("ctrl", "b")

    def test_ripple_delete_context_awareness(self):
        import video_editor
        with patch("pyautogui.hotkey") as mock_hotkey, patch("speaker.say"):
            # Premiere: Shift+Delete
            with patch("video_editor.ensure_editor_focus", return_value="premiere"):
                self.assertTrue(video_editor.ripple_delete(editor="premiere"))
                mock_hotkey.assert_called_with("shift", "delete")

            # DaVinci: Shift+Backspace
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                self.assertTrue(video_editor.ripple_delete(editor="davinci"))
                mock_hotkey.assert_called_with("shift", "backspace")

    def test_davinci_page_navigation(self):
        import video_editor
        with patch("video_editor.ensure_editor_focus", return_value="davinci"), \
                patch("pyautogui.hotkey") as mock_hotkey, patch("speaker.say"):
            video_editor.davinci_switch_page("color")
            mock_hotkey.assert_called_with("shift", "6")

            video_editor.davinci_switch_page("edit")
            mock_hotkey.assert_called_with("shift", "4")

            video_editor.davinci_switch_page("deliver")
            mock_hotkey.assert_called_with("shift", "8")

    def test_davinci_nodes_and_bypass(self):
        import video_editor
        with patch("video_editor.ensure_editor_focus", return_value="davinci"), \
                patch("pyautogui.hotkey") as mock_hotkey, patch("speaker.say"):
            video_editor.davinci_add_node("serial")
            mock_hotkey.assert_called_with("alt", "s")

            video_editor.davinci_add_node("parallel")
            mock_hotkey.assert_called_with("alt", "p")

            video_editor.davinci_toggle_bypass()
            mock_hotkey.assert_called_with("shift", "d")

    def test_premiere_lumetri_workspace(self):
        import video_editor
        with patch("video_editor.ensure_editor_focus", return_value="premiere"), \
                patch("pyautogui.hotkey") as mock_hotkey, patch("speaker.say"):
            video_editor.premiere_open_lumetri()
            mock_hotkey.assert_called_with("alt", "shift", "3")

    def test_adaptive_color_balance_and_node_tree(self):
        import video_editor
        with patch("pyautogui.hotkey") as mock_hotkey, patch("speaker.say"):
            # DaVinci Auto Balance (Alt+A)
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                video_editor.auto_balance_clip(editor="davinci")
                mock_hotkey.assert_called_with("alt", "a")

            # Premiere Lumetri Auto (Alt+Shift+3)
            with patch("video_editor.ensure_editor_focus", return_value="premiere"):
                video_editor.auto_balance_clip(editor="premiere")
                mock_hotkey.assert_called_with("alt", "shift", "3")

            # DaVinci Cinema Node Tree (Alt+A, Alt+S, Alt+S + Backup Ctrl+Alt+8)
            mock_hotkey.reset_mock()
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                video_editor.setup_cinema_node_tree(look="hollywood", editor="davinci")
                # 4 hotkeys: Ctrl+Alt+8 (backup), Alt+A (balance), Alt+S (look), Alt+S (grain)
                self.assertEqual(mock_hotkey.call_count, 4)

            # Shot Match (Shift+1)
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                video_editor.shot_match_clip(editor="davinci")
                mock_hotkey.assert_called_with("shift", "1")

            # Grade Memories: Save 2 (Ctrl+Alt+2), Load 2 (Shift+2)
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                video_editor.davinci_grade_memory("save", 2)
                mock_hotkey.assert_called_with("ctrl", "alt", "2")

                video_editor.davinci_grade_memory("load", 2)
                mock_hotkey.assert_called_with("shift", "2")

            # Revert Grade (Shift+8)
            with patch("video_editor.ensure_editor_focus", return_value="davinci"):
                video_editor.revert_grade()
                mock_hotkey.assert_called_with("shift", "8")

    def test_davinci_scripting_bridge(self):
        import video_editor
        mock_resolve = MagicMock()
        mock_pm = MagicMock()
        mock_proj = MagicMock()
        mock_tl = MagicMock()
        mock_clip = MagicMock()
        mock_clip.SetLUT.return_value = True

        mock_resolve.GetProjectManager.return_value = mock_pm
        mock_pm.GetCurrentProject.return_value = mock_proj
        mock_proj.GetCurrentTimeline.return_value = mock_tl
        mock_tl.GetCurrentVideoItem.return_value = mock_clip

        with patch("video_editor.get_bmd_script_app", return_value=mock_resolve), patch("speaker.say"):
            self.assertTrue(video_editor.apply_lut_to_current_clip(r"C:\test.cube", node_index=2))
            mock_clip.SetLUT.assert_called_with(2, r"C:\test.cube")

    def _create_mock_studio_setup(self, clip_count=40, fail_clip_indices=None):
        fail_indices = set(fail_clip_indices or [])
        clips = []
        for i in range(1, clip_count + 1):
            clip = MagicMock()
            clip.GetName.return_value = f"Clip_{i:02d}"
            if i in fail_indices:
                clip.SetLUT.return_value = False
            else:
                clip.SetLUT.return_value = True
            clips.append(clip)

        mock_resolve = MagicMock()
        mock_pm = MagicMock()
        mock_proj = MagicMock()
        mock_tl = MagicMock()

        mock_resolve.GetProjectManager.return_value = mock_pm
        mock_pm.GetCurrentProject.return_value = mock_proj
        mock_proj.GetCurrentTimeline.return_value = mock_tl
        mock_proj.GetName.return_value = "Commercial_Cut"
        mock_tl.GetItemListInTrack.return_value = clips
        mock_proj.AddRenderJob.return_value = "job_1"
        mock_proj.IsRenderingInProgress.side_effect = [True, False]

        return mock_resolve, mock_proj, mock_tl, clips

    def test_full_video_grading_studio_40_clips_success(self):
        import video_editor
        mock_resolve, mock_proj, mock_tl, clips = self._create_mock_studio_setup(40)

        with patch("video_editor.get_bmd_script_app", return_value=mock_resolve), \
                patch("speaker.say"), \
                patch("color_grade.generate_cube_lut", return_value=r"C:\test.cube"):
            res = video_editor.grade_full_video(look="hollywood_kodak2383", export=True)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["completed"], 40)
            self.assertEqual(len(res["missed"]), 0)
            self.assertIsNotNone(res["exported"])
            for clip in clips:
                clip.SetLUT.assert_called_with(2, r"C:\test.cube")
            mock_proj.AddRenderJob.assert_called_once()
            mock_proj.StartRendering.assert_called_with("job_1")

    def test_full_video_grading_per_clip_failure_resilience(self):
        import video_editor
        mock_resolve, mock_proj, mock_tl, clips = self._create_mock_studio_setup(40, fail_clip_indices=[5, 15])

        with patch("video_editor.get_bmd_script_app", return_value=mock_resolve), \
                patch("speaker.say"), \
                patch("color_grade.generate_cube_lut", return_value=r"C:\test.cube"):
            res = video_editor.grade_full_video(look="teal_orange", export=False)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["completed"], 38)
            self.assertEqual(res["missed"], ["Clip_05", "Clip_15"])
            self.assertEqual(len(clips), 40)
            for clip in clips:
                clip.SetLUT.assert_called_once()

    def test_full_video_grading_cancel_mid_run(self):
        import video_editor
        mock_resolve, mock_proj, mock_tl, clips = self._create_mock_studio_setup(40)

        def side_effect_set_lut(node, path):
            if side_effect_set_lut.call_count == 12:
                video_editor.cancel_full_video_grading()
            side_effect_set_lut.call_count += 1
            return True
        side_effect_set_lut.call_count = 1

        for c in clips:
            c.SetLUT.side_effect = side_effect_set_lut

        with patch("video_editor.get_bmd_script_app", return_value=mock_resolve), \
                patch("speaker.say"), \
                patch("color_grade.generate_cube_lut", return_value=r"C:\test.cube"):
            res = video_editor.grade_full_video(look="bollywood_golden_hour")
            self.assertEqual(res["status"], "cancelled")
            self.assertEqual(res["completed"], 12)
            self.assertEqual(res["total"], 40)

    def test_full_video_grading_studio_absent_takes_free_path(self):
        import video_editor
        with patch("video_editor.probe_studio_bridge", return_value=False), \
                patch("video_editor.ensure_editor_focus", return_value="davinci"), \
                patch("pyautogui.hotkey") as mock_hotkey, \
                patch("pyautogui.press") as mock_press, \
                patch("speaker.say"), \
                patch("color_grade.generate_cube_lut", return_value=r"C:\test.cube"):
            res = video_editor.grade_full_video(look="teal_orange", export=True)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res.get("path"), "free_fallback")
            self.assertGreaterEqual(mock_press.call_count, 10)
            mock_hotkey.assert_any_call("shift", "8")

    def test_full_video_grading_no_timeline(self):
        import video_editor
        mock_resolve = MagicMock()
        mock_pm = MagicMock()
        mock_proj = MagicMock()
        mock_resolve.GetProjectManager.return_value = mock_pm
        mock_pm.GetCurrentProject.return_value = mock_proj
        mock_proj.GetCurrentTimeline.return_value = None

        with patch("video_editor.get_bmd_script_app", return_value=mock_resolve), \
                patch("speaker.say") as mock_say:
            res = video_editor.grade_full_video()
            self.assertEqual(res["status"], "error")
            mock_say.assert_called_with("No open timeline.")

    def test_full_video_grading_voice_intents(self):
        with patch("actions.do_video_edit", return_value=True) as mock_edit:
            self.assertTrue(actions.try_fast_local_intent("grade this full video"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "teal_orange"})

            self.assertTrue(actions.try_fast_local_intent("grade this video with kodak 2383"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "kodak 2383"})

            self.assertTrue(actions.try_fast_local_intent("grade timeline"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "teal_orange"})

            self.assertTrue(actions.try_fast_local_intent("stop grading"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("cancel grading"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            # Hinglish with & without look
            self.assertTrue(actions.try_fast_local_intent("poora video grade karo"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "teal_orange"})

            self.assertTrue(actions.try_fast_local_intent("kripya full video grade karo kodak 2383 ke saath"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "kodak 2383"})

            self.assertTrue(actions.try_fast_local_intent("timeline grade karo golden hour ke saath"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "golden hour"})

            self.assertTrue(actions.try_fast_local_intent("grading roko"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("zara grading band karo"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("grading cancel karo"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            # Devanagari Hindi with & without look (same shape as line 2020)
            self.assertTrue(actions.try_fast_local_intent("पूरा वीडियो ग्रेड करो"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "teal_orange"})

            self.assertTrue(actions.try_fast_local_intent("पूरा वीडियो ग्रेड करो कोडक के साथ"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "kodak 2383"})

            self.assertTrue(actions.try_fast_local_intent("टाइमलाइन ग्रेड करो गोल्डन ऑवर के साथ"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "golden hour"})

            self.assertTrue(actions.try_fast_local_intent("फुल वीडियो ग्रेड करो मसाला के साथ"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "masala"})

            self.assertTrue(actions.try_fast_local_intent("कृपया पूरा वीडियो ग्रेड करो विंटेज के साथ"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "warm_vintage"})

            self.assertTrue(actions.try_fast_local_intent("जरा टाइमलाइन ग्रेड करो एक्शन के साथ"))
            mock_edit.assert_called_with({"op": "grade_full_video", "look": "action"})

            # Devanagari Cancel patterns
            self.assertTrue(actions.try_fast_local_intent("ग्रेडिंग रोको"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("ग्रेडिंग बंद करो"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("ग्रेडिंग कैंसिल करो"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("ग्रेडिंग कैंसल करो"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("कृपया ग्रेडिंग रद्द करो"))
            mock_edit.assert_called_with({"op": "stop_grading"})

            self.assertTrue(actions.try_fast_local_intent("ज़रा ग्रेडिंग रोको"))
            mock_edit.assert_called_with({"op": "stop_grading"})

    def test_universal_3d_cube_lut_generator(self):
        import color_grade
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".cube", delete=False) as tf:
            temp_lut = tf.name

        try:
            # Test Hollywood Kodak 2383
            path = color_grade.generate_cube_lut(preset="hollywood_kodak2383", size=17, output_path=temp_lut)
            self.assertTrue(os.path.exists(path))
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("LUT_3D_SIZE 17", content)
            self.assertIn("Kodak", content)
            lines = [l.strip() for l in content.strip().split("\n") if l.strip() and not l.startswith("#") and not l.startswith("LUT_") and not l.startswith("TITLE")]
            self.assertEqual(len(lines), 17 * 17 * 17)
            first_vals = list(map(float, lines[0].split()))
            self.assertEqual(len(first_vals), 3)
            self.assertTrue(all(0.0 <= v <= 1.0 for v in first_vals))

            # Test Bollywood Golden Hour
            path_bg = color_grade.generate_cube_lut(preset="bollywood_golden_hour", size=5, output_path=temp_lut)
            self.assertTrue(os.path.exists(path_bg))

            # Test Camera Log unwrap
            path_log = color_grade.generate_cube_lut(preset="sony_slog3", size=5, output_path=temp_lut)
            self.assertTrue(os.path.exists(path_log))
        finally:
            if os.path.exists(temp_lut):
                try:
                    os.remove(temp_lut)
                except Exception:
                    pass

    def test_fast_local_video_and_color_routing(self):
        with patch("actions.do_video_edit", return_value=True) as mock_edit, \
                patch("actions.do_color_grade", return_value=True) as mock_color:
            
            # English editing & shortcuts
            self.assertTrue(actions.try_fast_local_intent("cut clip"))
            mock_edit.assert_called_with({"op": "cut"})

            self.assertTrue(actions.try_fast_local_intent("ripple delete"))
            mock_edit.assert_called_with({"op": "ripple_delete"})

            self.assertTrue(actions.try_fast_local_intent("switch to color page"))
            mock_edit.assert_called_with({"op": "switch_page", "page": "color"})

            self.assertTrue(actions.try_fast_local_intent("add color node"))
            mock_edit.assert_called_with({"op": "add_node", "kind": "serial"})

            self.assertTrue(actions.try_fast_local_intent("open lumetri color"))
            mock_edit.assert_called_with({"op": "lumetri"})

            # Adaptive Color & Memories
            self.assertTrue(actions.try_fast_local_intent("auto balance clip"))
            mock_edit.assert_called_with({"op": "auto_balance"})

            self.assertTrue(actions.try_fast_local_intent("setup cinema node tree"))
            mock_edit.assert_called_with({"op": "node_tree", "look": "hollywood"})

            self.assertTrue(actions.try_fast_local_intent("match shot"))
            mock_edit.assert_called_with({"op": "shot_match"})

            self.assertTrue(actions.try_fast_local_intent("save grade memory 3"))
            mock_edit.assert_called_with({"op": "save_memory", "memory": 3})

            self.assertTrue(actions.try_fast_local_intent("load grade memory 3"))
            mock_edit.assert_called_with({"op": "load_memory", "memory": 3})

            # Hollywood & Bollywood LUT routing
            self.assertTrue(actions.try_fast_local_intent("apply kodak 2383 lut"))
            mock_color.assert_called_with({"look": "kodak 2383"})

            self.assertTrue(actions.try_fast_local_intent("apply bollywood golden hour lut"))
            mock_color.assert_called_with({"look": "bollywood golden hour"})

            self.assertTrue(actions.try_fast_local_intent("apply masala vibrant lut"))
            mock_color.assert_called_with({"look": "masala vibrant"})

            self.assertTrue(actions.try_fast_local_intent("apply sony slog3 lut"))
            mock_color.assert_called_with({"look": "sony slog3"})

            # Revert Grade / Safe Undo
            self.assertTrue(actions.try_fast_local_intent("revert grade"))
            mock_edit.assert_called_with({"op": "revert"})

            self.assertTrue(actions.try_fast_local_intent("undo grade"))
            mock_edit.assert_called_with({"op": "revert"})

            # Hinglish editing
            self.assertTrue(actions.try_fast_local_intent("clip cut karo"))
            self.assertTrue(actions.try_fast_local_intent("clip balance karo"))
            self.assertTrue(actions.try_fast_local_intent("cinema node tree banao"))
            self.assertTrue(actions.try_fast_local_intent("shot match karo"))
            self.assertTrue(actions.try_fast_local_intent("grade memory 2 save karo"))
            self.assertTrue(actions.try_fast_local_intent("grade wapas karo"))
            self.assertTrue(actions.try_fast_local_intent("kodak 2383 lut lagao"))
            self.assertTrue(actions.try_fast_local_intent("bollywood golden lut lagao"))

            # Devanagari editing
            self.assertTrue(actions.try_fast_local_intent("क्लिप काटो"))
            self.assertTrue(actions.try_fast_local_intent("क्लिप बैलेंस करो"))
            self.assertTrue(actions.try_fast_local_intent("सिनेमा नोड ट्री बनाओ"))
            self.assertTrue(actions.try_fast_local_intent("शॉट मैच करो"))
            self.assertTrue(actions.try_fast_local_intent("ग्रेड वापस करो"))
            self.assertTrue(actions.try_fast_local_intent("कोडक लट लगाओ"))
            self.assertTrue(actions.try_fast_local_intent("गोल्डन ऑवर लट बनाओ"))

    def test_run_brain_actions_video_dispatch(self):
        with patch.object(actions, "do_video_edit", return_value=True) as mock_edit, \
                patch.object(actions, "do_color_grade", return_value=True) as mock_color:
            self.assertTrue(actions.run_brain_actions([{"do": "video_edit", "op": "cut"}]))
            mock_edit.assert_called_once_with({"do": "video_edit", "op": "cut"})

            self.assertTrue(actions.run_brain_actions([{"do": "color_grade", "look": "hollywood_kodak2383"}]))
            mock_color.assert_called_once_with({"do": "color_grade", "look": "hollywood_kodak2383"})


class SmartAssistantTests(unittest.TestCase):
    """Hermetic unit test suite verifying solutions for all 8 real-world voice problems."""

    def setUp(self):
        actions.SESSION.clear()

    def test_problem_1_compound_dual_app_dispatch(self):
        """Problem 1: App + Workflow compound commands (e.g. 'open chrome and open Aman's chat in WhatsApp')."""
        with patch.object(actions, "do_open", return_value=True) as mock_open, \
                patch.object(actions, "do_whatsapp_chat", return_value=True) as mock_wa, \
                patch.object(actions, "_parse_and_run_impl", wraps=actions._parse_and_run_impl):
            
            # English compound
            self.assertTrue(actions.is_compound_goal("open chrome and open aman's chat in whatsapp"))
            res = actions.try_local_compound_dispatch("open chrome and open aman's chat in whatsapp")
            self.assertTrue(res)
            mock_open.assert_called_with("chrome")
            mock_wa.assert_called_with("aman", message=None)

            # Hinglish compound with 'aur'
            mock_open.reset_mock()
            mock_wa.reset_mock()
            self.assertTrue(actions.is_compound_goal("chrome kholo aur whatsapp pe aman ki chat kholo"))
            res2 = actions.try_local_compound_dispatch("chrome kholo aur whatsapp pe aman ki chat kholo")
            self.assertTrue(res2)
            mock_open.assert_called_with("chrome")
            mock_wa.assert_called_with("aman", message=None)

    def test_problem_2_ordinal_video_and_search_selection(self):
        """Problem 2: Ordinal selection with prepositions on YouTube, Google, and screen."""
        with patch.object(actions, "do_gemini_screen_click", return_value=True) as mock_click:
            # English with 'on YouTube'
            self.assertTrue(actions.try_fast_local_intent("open 2nd video on YouTube"))
            mock_click.assert_called_with("the 2nd video card or thumbnail on screen")

            self.assertTrue(actions.try_fast_local_intent("play second video on youtube"))
            self.assertTrue(actions.try_fast_local_intent("click 1st search result on google"))
            self.assertTrue(actions.try_fast_local_intent("open the top result"))
            self.assertTrue(actions.try_fast_local_intent("open the second one"))

            # Hinglish
            self.assertTrue(actions.try_fast_local_intent("dusra video chalao"))
            mock_click.assert_called_with("dusra video")

            self.assertTrue(actions.try_fast_local_intent("2nd video play karo youtube par"))

            # Devanagari
            self.assertTrue(actions.try_fast_local_intent("दूसरा वीडियो चलाओ"))
            mock_click.assert_called_with("दूसरा video")

            self.assertTrue(actions.try_fast_local_intent("पहला गाना चलाओ यूट्यूब पर"))

    def test_problem_3_whatsapp_chat_automation(self):
        """Problem 3: Native WhatsApp chat jumping, contact search, and message drafting."""
        with patch("actions.activate_app_window", return_value=True), \
                patch("pyautogui.hotkey") as mock_hotkey, \
                patch("pyautogui.typewrite") as mock_type, \
                patch("pyautogui.press") as mock_press, \
                patch("speaker.say"):

            # Calling do_whatsapp_chat
            actions.do_whatsapp_chat("Aman Mishra", message="Hello from Melody")
            mock_hotkey.assert_any_call("ctrl", "f")
            mock_type.assert_any_call("Aman Mishra", interval=0.03)
            mock_press.assert_any_call("enter")
            self.assertEqual(actions.SESSION.last_contact, "Aman Mishra")
            self.assertEqual(actions.SESSION.last_app, "whatsapp")

        # Fast voice routing
        with patch.object(actions, "do_whatsapp_chat") as mock_wa:
            self.assertTrue(actions.try_fast_local_intent("open chat Aman in whatsapp"))
            mock_wa.assert_called_with("Aman", message=None)

            self.assertTrue(actions.try_fast_local_intent("open Aman's chat in whatsapp"))
            mock_wa.assert_called_with("Aman", message=None)

            self.assertTrue(actions.try_fast_local_intent("message Aman on whatsapp saying I will be late"))
            mock_wa.assert_called_with("Aman", message="I will be late")

            # Hinglish & Devanagari
            self.assertTrue(actions.try_fast_local_intent("whatsapp pe aman ki chat kholo"))
            mock_wa.assert_called_with("aman", message=None)

            self.assertTrue(actions.try_fast_local_intent("व्हाट्सएप पर अमन की चैट खोलो"))
            mock_wa.assert_called_with("अमन", message=None)

    def test_problem_4_youtube_player_hotkeys(self):
        """Problem 4: In-player YouTube media controls (skip ad, captions, speed, scrubbing)."""
        with patch("pyautogui.press") as mock_press, \
                patch("pyautogui.hotkey") as mock_hotkey, \
                patch.object(actions, "is_youtube_focused", return_value=True), \
                patch("speaker.say"):

            # skip ad via OCR or Tab+Enter
            with patch.object(actions, "do_ocr_click", return_value=True):
                self.assertTrue(actions.do_youtube_control("skip_ad"))

            with patch.object(actions, "do_ocr_click", return_value=False):
                self.assertTrue(actions.do_youtube_control("skip_ad"))
                mock_press.assert_any_call("tab")
                mock_press.assert_any_call("enter")

            # Captions 'c'
            actions.do_youtube_control("captions")
            mock_press.assert_called_with("c")

            # Speed up 'Shift+.'
            actions.do_youtube_control("speed_up")
            mock_hotkey.assert_called_with("shift", ".")

            # Rewind 'j'
            actions.do_youtube_control("rewind")
            mock_press.assert_called_with("j")

        # Voice routing
        with patch.object(actions, "do_youtube_control") as mock_yt:
            self.assertTrue(actions.try_fast_local_intent("skip the ad"))
            mock_yt.assert_called_with("skip_ad")

            self.assertTrue(actions.try_fast_local_intent("ad skip karo"))
            mock_yt.assert_called_with("skip_ad")

            self.assertTrue(actions.try_fast_local_intent("ऐड स्किप करो"))
            mock_yt.assert_called_with("skip_ad")

            self.assertTrue(actions.try_fast_local_intent("turn on captions"))
            mock_yt.assert_called_with("captions")

            self.assertTrue(actions.try_fast_local_intent("speed up video"))
            mock_yt.assert_called_with("speed_up")

            self.assertTrue(actions.try_fast_local_intent("rewind 10 seconds"))
            mock_yt.assert_called_with("rewind")

    def test_problem_5_cross_app_pipelines(self):
        """Problem 5: Cross-app pipelines ('copy from X and paste into Y')."""
        with patch.object(actions, "do_clipboard") as mock_clip, \
                patch.object(actions, "do_open") as mock_open, \
                patch.object(actions, "do_wait_window", return_value=True), \
                patch("speaker.say"):

            self.assertTrue(actions.try_fast_local_intent("copy this and paste it in notepad"))
            mock_clip.assert_any_call("copy")
            mock_open.assert_called_with("notepad")
            mock_clip.assert_any_call("paste")

        with patch.object(actions, "do_clipboard") as mock_clip, \
                patch.object(actions, "do_browser_search") as mock_search, \
                patch("pyperclip.paste", return_value="12345678"), \
                patch("speaker.say"):

            self.assertTrue(actions.try_fast_local_intent("copy this and search on google"))
            mock_clip.assert_called_with("copy")
            mock_search.assert_called_with("12345678")

    def test_problem_6_session_context_tracking(self):
        """Problem 6: SessionContext tracking across calls for multi-turn pronoun resolution."""
        actions.SESSION.update(app="chrome", domain="youtube.com", query="lofi hip hop", contact="Aman")
        self.assertEqual(actions.SESSION.last_app, "chrome")
        self.assertEqual(actions.SESSION.last_domain, "youtube.com")
        self.assertEqual(actions.SESSION.last_search_query, "lofi hip hop")
        self.assertEqual(actions.SESSION.last_contact, "Aman")

        # Verify that try_brain builds context string from SESSION
        with patch("brain.is_configured", return_value=True), \
                patch("actions.get_active_window_title", return_value="Google Chrome"), \
                patch("brain.understand", return_value=[{"do": "say", "text": "OK"}]) as mock_und, \
                patch("speaker.say"):
            actions.try_brain("open it")
            ctx_arg = mock_und.call_args[1].get("active_window")
            self.assertIn("Active Window: Google Chrome", ctx_arg)
            self.assertIn("Last App: chrome", ctx_arg)
            self.assertIn("Last Site: youtube.com", ctx_arg)
            self.assertIn("Last Contact: Aman", ctx_arg)

    def test_problem_7_browser_tab_search(self):
        """Problem 7: Chrome/Edge Tab Search navigation via Ctrl+Shift+A."""
        with patch("pyautogui.hotkey") as mock_hotkey, \
                patch("pyautogui.typewrite") as mock_type, \
                patch("pyautogui.press") as mock_press, \
                patch("speaker.say"):

            actions.do_browser_switch_tab("YouTube")
            mock_hotkey.assert_called_with("ctrl", "shift", "a")
            mock_type.assert_called_with("YouTube", interval=0.02)
            mock_press.assert_called_with("enter")

        # Voice routing
        with patch.object(actions, "do_browser_switch_tab") as mock_tab:
            self.assertTrue(actions.try_fast_local_intent("switch to YouTube tab"))
            mock_tab.assert_called_with("YouTube")

            self.assertTrue(actions.try_fast_local_intent("go to github tab"))
            mock_tab.assert_called_with("github")

            self.assertTrue(actions.try_fast_local_intent("youtube tab par jao"))
            mock_tab.assert_called_with("youtube")

            self.assertTrue(actions.try_fast_local_intent("यूट्यूब टैब पर जाओ"))
            mock_tab.assert_called_with("यूट्यूब")

    def test_problem_8_stt_phonetic_normalization(self):
        """Problem 8: STT mishearings ('what's up' -> 'whatsapp', 'a man' -> 'aman')."""
        self.assertEqual(actions.fix_stt("open what's up"), "open whatsapp")
        self.assertEqual(actions.fix_stt("open whats app"), "open whatsapp")
        self.assertEqual(actions.fix_stt("play on you tube"), "play on youtube")
        self.assertEqual(actions.fix_stt("open a man's chat in whatsapp"), "open aman's chat in whatsapp")
        self.assertEqual(actions.fix_stt("message a man on whatsapp"), "message aman on whatsapp")

        # Multilingual alias resolution
        self.assertEqual(actions.resolve_app_name("व्हाट्सएप"), "whatsapp")
        self.assertEqual(actions.resolve_app_name("यूट्यूब"), "youtube")
        self.assertEqual(actions.resolve_app_name("अमन"), "aman")


class FlexibleSmartArchitectureTests(unittest.TestCase):
    def setUp(self):
        actions.SESSION.clear()

    def test_pillar_1_capability_registry(self):
        """Pillar 1: Capability Registry table generates prompt, Jev choices, help text, and validators."""
        import capabilities
        caps = capabilities.REGISTRY.all()
        self.assertGreaterEqual(len(caps), 28)

        # Prompt text generation
        prompt_text = capabilities.REGISTRY.generate_gemini_prompt_text()
        self.assertIn("Allowed actions:", prompt_text)
        self.assertIn('"do":"open"', prompt_text)
        self.assertIn('"do":"searchable_app"', prompt_text)
        self.assertIn('"do":"video_edit"', prompt_text)

        # Jev choices generation
        jev_choices = capabilities.REGISTRY.generate_jev_choices()
        self.assertIn("open", jev_choices)
        self.assertIn("stop", jev_choices)
        self.assertIn("searchable_app", jev_choices)

        # Help text generation
        help_text = capabilities.REGISTRY.generate_help_text()
        self.assertIn("Available Melody capabilities:", help_text)
        self.assertIn("searchable_app", help_text)

        # Schema validation
        valid, _ = capabilities.REGISTRY.validate_action({"do": "open", "app": "notepad"})
        self.assertTrue(valid)
        invalid, err = capabilities.REGISTRY.validate_action({"do": "open"})
        self.assertFalse(invalid)
        self.assertIn("missing required parameter", err)
        unknown, uerr = capabilities.REGISTRY.validate_action({"do": "non_existent_op"})
        self.assertFalse(unknown)
        self.assertIn("Unknown action", uerr)

    def test_pillar_2_planner_first_and_action_validation(self):
        """Pillar 2: Action schemas validate before execution and invalid schemas are handled gracefully."""
        with patch("actions.speaker.say"), \
             patch("actions.do_open") as mock_open:
            res = actions.run_brain_actions([{"do": "open", "app": "notepad"}])
            self.assertTrue(res)
            mock_open.assert_called_with("notepad")

    def test_pillar_3_generalized_searchable_app(self):
        """Pillar 3: WhatsApp, Slack, Telegram, Discord run through single searchable-app skill."""
        import searchable_app
        with patch("pyautogui.hotkey") as mock_hotkey, \
             patch("pyautogui.typewrite") as mock_type, \
             patch("pyautogui.press"), \
             patch.object(actions.speaker, "say"), \
             patch.object(actions, "activate_app_window", return_value=True):

            # WhatsApp uses Ctrl+F
            actions.do_whatsapp_chat("Aman Mishra", message="Hello!")
            mock_hotkey.assert_called_with("ctrl", "f")
            mock_type.assert_any_call("Aman Mishra", interval=0.03)

            # Slack uses Ctrl+K
            mock_hotkey.reset_mock()
            mock_type.reset_mock()
            actions.do_slack_chat("General")
            mock_hotkey.assert_called_with("ctrl", "k")
            mock_type.assert_called_with("General", interval=0.03)

            # Telegram generic row uses Ctrl+K
            mock_hotkey.reset_mock()
            actions.do_searchable_app("telegram", "Hitanshi")
            mock_hotkey.assert_called_with("ctrl", "k")

            # Generic pick_from_list for visual selections
            items = [
                {"name": "Alpha", "aliases": ["first", "1"]},
                {"name": "Beta", "aliases": ["second", "2"]},
            ]
            self.assertEqual(searchable_app.pick_from_list(items, "second")["name"], "Beta")
            self.assertEqual(searchable_app.pick_from_list(items, "1")["name"], "Alpha")

    def test_pillar_4_closed_loop_verification(self):
        """Pillar 4: Real closed-loop verifiers inspect state and catch failures."""
        import verification
        import tempfile

        # 1. File verification
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"sample data")
            temp_path = f.name
        try:
            self.assertTrue(verification.verify_file_written(temp_path, min_bytes=5))
            self.assertFalse(verification.verify_file_written("C:/non_existent_melody_file.xyz"))
            ok, _ = verification.verify_action("file_write", {"path": temp_path})
            self.assertTrue(ok)
            fail_ok, fail_err = verification.verify_action("file_write", {"path": "C:/non_existent_melody_file.xyz"})
            self.assertFalse(fail_ok)
            self.assertIn("was not written", fail_err)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

        # 2. Clipboard verification
        with patch("pyperclip.paste", side_effect=["new_content", "same_content"]):
            self.assertTrue(verification.verify_clipboard(initial_clip="initial"))
            self.assertFalse(verification.verify_clipboard(initial_clip="same_content"))

    def test_pillar_5_correction_memory(self):
        """Pillar 5: Spoken corrections pair with prior command and store in persistent correction memory."""
        import brain
        # 1. Prefix detection
        self.assertEqual(brain.detect_correction_prefix("no, I meant open whatsapp"), "open whatsapp")
        self.assertEqual(brain.detect_correction_prefix("not that, open chrome"), "open chrome")
        self.assertEqual(brain.detect_correction_prefix("actually, search youtube"), "search youtube")
        self.assertEqual(brain.detect_correction_prefix("correction: open notepad"), "open notepad")
        self.assertIsNone(brain.detect_correction_prefix("open notepad"))

        # 2. Record & recall correction
        plan = [{"do": "open", "app": "whatsapp"}, {"do": "say", "text": "Opened WhatsApp"}]
        brain.record_correction("open whats up test", plan)
        try:
            recalled = brain.get_cached_actions("open whats up test")
            self.assertEqual(recalled, plan)
        finally:
            with brain._CORRECTIONS_LOCK:
                corrs = brain._load_corrections()
                corrs.pop("open whats up test", None)

        # 3. End-to-end speech correction flow
        actions.SESSION.update(raw="open wrong app")
        with patch.object(actions.speaker, "say"), \
             patch.object(actions, "do_open", return_value=True) as mock_open, \
             patch("brain.record_correction") as mock_record:
            res = actions.parse_and_run("no, I meant open notepad")
            self.assertTrue(res)
            mock_open.assert_called_with("notepad")


class ClipboardVerificationTests(unittest.TestCase):
    """Tests for verified clipboard copy/cut operations with ask_user fallback."""

    def test_copy_this_selected_text_silently_succeeds(self):
        clip_states = ["old_clip", "newly selected text"]
        def _mock_paste():
            if clip_states:
                return clip_states.pop(0)
            return "newly selected text"

        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", side_effect=_mock_paste), \
             patch("actions.speaker.say") as mock_say, \
             patch("actions.ask_user") as mock_ask:
            res = actions.parse_and_run("copy this")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "c")
            mock_say.assert_called_with("Copied")
            mock_ask.assert_not_called()

    def test_copy_this_empty_selection_asks_user(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", return_value="old_clip"), \
             patch("actions.speaker.say") as mock_say, \
             patch("actions.ask_user") as mock_ask:
            res = actions.parse_and_run("copy this")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "c")
            mock_say.assert_not_called()
            mock_ask.assert_called_once_with(
                "Nothing was selected — select the text, or tell me what to copy.",
                context="copy_target"
            )

    def test_cut_this_selected_text_silently_succeeds(self):
        clip_states = ["old_clip", "cut text"]
        def _mock_paste():
            if clip_states:
                return clip_states.pop(0)
            return "cut text"

        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", side_effect=_mock_paste), \
             patch("actions.speaker.say") as mock_say, \
             patch("actions.ask_user") as mock_ask:
            res = actions.parse_and_run("cut this")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "x")
            mock_say.assert_called_with("Cut")
            mock_ask.assert_not_called()

    def test_cut_this_empty_selection_asks_user(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", return_value="old_clip"), \
             patch("actions.speaker.say") as mock_say, \
             patch("actions.ask_user") as mock_ask:
            res = actions.parse_and_run("cut this")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "x")
            mock_say.assert_not_called()
            mock_ask.assert_called_once_with(
                "Nothing was selected — select the text, or tell me what to copy.",
                context="cut_target"
            )


class ClosedLoopVerificationTests(unittest.TestCase):
    """Hermetic unit tests for verified action execution and focus guards."""

    def test_paste_empty_clipboard_asks_user(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", return_value=""), \
             patch("actions.ask_user") as mock_ask:
            res = actions.do_clipboard("paste")
            self.assertFalse(res)
            mock_hotkey.assert_not_called()
            mock_ask.assert_called_once_with(
                "Clipboard is empty — copy something first, or tell me what to paste.",
                context="paste_target"
            )

    def test_paste_non_empty_clipboard_succeeds(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", return_value="some text"), \
             patch("actions.ask_user") as mock_ask:
            res = actions.do_clipboard("paste")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "v")
            mock_ask.assert_not_called()

    def test_save_as_dialog_detection(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.verify_dialog_open", return_value=True), \
             patch("actions.speaker.say") as mock_say:
            res = actions.do_clipboard("save")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "s")
            mock_say.assert_called_with("Save dialog is open. Please choose a filename.")

    def test_save_normal_file_saved_confirmation(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.verify_dialog_open", return_value=False), \
             patch("actions.speaker.say") as mock_say:
            res = actions.do_clipboard("save")
            self.assertTrue(res)
            mock_hotkey.assert_called_with("ctrl", "s")
            mock_say.assert_called_with("Saved")

    def test_window_operations_verified_success_and_failure(self):
        # 1. Close window failure
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.get_foreground_hwnd", return_value=1234), \
             patch("verification.verify_window_closed", return_value=False), \
             patch("actions.speaker.say") as mock_say:
            actions.do_close_window()
            mock_hotkey.assert_called_with("alt", "f4")
            mock_say.assert_called_with("Window did not close.")

        # 2. Minimize failure
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.get_foreground_hwnd", return_value=1234), \
             patch("verification.verify_window_minimized", return_value=False), \
             patch("actions.speaker.say") as mock_say:
            actions.do_minimize()
            mock_hotkey.assert_called_with("win", "down")
            mock_say.assert_called_with("Could not minimize window.")

        # 3. Maximize failure
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.get_foreground_hwnd", return_value=1234), \
             patch("verification.verify_window_maximized", return_value=False), \
             patch("actions.speaker.say") as mock_say:
            actions.do_maximize()
            mock_hotkey.assert_called_with("win", "up")
            mock_say.assert_called_with("Could not maximize window.")

        # 4. Switch failure
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.get_foreground_hwnd", return_value=1234), \
             patch("verification.verify_window_switched", return_value=False), \
             patch("actions.speaker.say") as mock_say:
            actions.do_switch()
            mock_hotkey.assert_called_with("alt", "tab")
            mock_say.assert_called_with("No other window to switch to.")

    def test_youtube_focus_guard_blocks_when_not_focused(self):
        with patch("actions.is_youtube_focused", return_value=False), \
             patch("actions.activate_app_window", return_value=False), \
             patch("actions.speaker.say") as mock_say, \
             patch("pyautogui.press") as mock_press:
            res = actions.do_youtube_control("mute")
            self.assertFalse(res)
            mock_press.assert_not_called()
            mock_say.assert_called_with("YouTube is not focused.")

    def test_browser_focus_guard_blocks_when_browser_not_open(self):
        with patch("actions.get_active_window_title", return_value="Visual Studio Code"), \
             patch("actions.activate_app_window", return_value=False), \
             patch("actions.speaker.say") as mock_say, \
             patch("pyautogui.hotkey") as mock_hotkey:
            res = actions.do_browser_new_tab()
            self.assertFalse(res)
            mock_hotkey.assert_not_called()
            mock_say.assert_called_with("Browser is not open.")

    def test_do_open_unknown_app_reports_could_not_find(self):
        actions._PENDING_CONTEXT = None
        actions._PENDING_APP = None
        try:
            with patch("actions.speaker.say") as mock_say:
                res = actions.do_open("fakeunknownbinary")
                self.assertFalse(res)
                # Smart not-found: still reports not-found, then offers browser fallback.
                mock_say.assert_any_call("Couldn't find fakeunknownbinary.")
                self.assertEqual(actions._PENDING_CONTEXT, "open_not_found_browser")
                self.assertEqual(actions._PENDING_APP, "fakeunknownbinary")
        finally:
            actions._PENDING_CONTEXT = None
            actions._PENDING_QUESTION = None
            actions._PENDING_TIME = 0.0
            actions._PENDING_APP = None

    def test_cross_app_pipeline_aborts_on_empty_copy(self):
        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", return_value=""), \
             patch("actions.ask_user") as mock_ask, \
             patch("actions.speaker.say") as mock_say, \
             patch.object(actions, "do_open") as mock_open, \
             patch("verification.verify_clipboard", return_value=False):
            res = actions.try_fast_local_intent("copy this and paste it in notepad")
            self.assertFalse(res)
            mock_ask.assert_called_once_with(
                "Nothing was selected — select the text, or tell me what to copy.",
                context="copy_target"
            )
            mock_open.assert_not_called()

    def test_searchable_app_focus_check_failure(self):
        import searchable_app
        with patch("actions.activate_app_window", return_value=False), \
             patch("os.startfile"), \
             patch("subprocess.Popen"), \
             patch("webbrowser.open"), \
             patch("actions.speaker.say") as mock_say, \
             patch("pyautogui.hotkey") as mock_hotkey:
            res = searchable_app.do_searchable_app(
                "whatsapp",
                "Aman",
                speaker=actions.speaker,
                actions_mod=actions
            )
            self.assertFalse(res)
            mock_hotkey.assert_not_called()
            mock_say.assert_called_with("Could not focus Whatsapp.")

    def test_long_task_grade_full_video_runs_in_worker_thread(self):
        with patch("threading.Thread") as mock_thread:
            mock_inst = mock_thread.return_value
            res = actions.do_video_edit({"op": "grade_full_video", "look": "teal_orange"})
            self.assertTrue(res)
            mock_thread.assert_called_once()
            self.assertEqual(mock_thread.call_args[1]["name"], "grade_full_video_worker")
            mock_inst.start.assert_called_once()

    def test_correction_staleness_window_prevents_stale_pairing(self):
        # Setup session with command from 300 seconds ago
        actions.SESSION.clear()
        actions.SESSION.history.append({
            "time": time.time() - 300.0,
            "app": None,
            "domain": None,
            "query": None,
            "contact": None,
            "raw": "open chrome",
        })
        actions.SESSION.last_raw = "open chrome"

        with patch("actions.speaker.say") as mock_say, \
             patch("brain.record_correction") as mock_record, \
             patch.object(actions, "do_open", return_value=True):
            res = actions.parse_and_run("actually, open notepad")
            self.assertTrue(res)
            # Must NOT record correction for stale command (>120s)
            mock_record.assert_not_called()
            # Must NOT claim updated for next time
            for call in mock_say.call_args_list:
                self.assertNotIn("updated for next time", str(call))

    def test_correction_no_plan_does_not_claim_updated(self):
        actions.SESSION.clear()
        actions.SESSION.history.append({
            "time": time.time(),
            "app": None,
            "domain": None,
            "query": None,
            "contact": None,
            "raw": "gibberish command",
        })
        actions.SESSION.last_raw = "gibberish command"

        with patch("actions.speaker.say") as mock_say, \
             patch("brain.get_cached_actions", return_value=None), \
             patch("actions.resolve_app_name", return_value=None), \
             patch("brain.record_correction") as mock_record:
            res = actions.parse_and_run("no, I meant randomunmatchablexyz")
            mock_record.assert_not_called()
            for call in mock_say.call_args_list:
                self.assertNotIn("updated for next time", str(call))

    def test_deduplicated_handlers_screenshot_volume_downloads(self):
        with patch.object(actions, "do_screenshot", return_value=True) as mock_shot:
            self.assertTrue(actions.parse_and_run("screenshot"))
            self.assertTrue(actions.parse_and_run("take screenshot"))
            self.assertTrue(actions.parse_and_run("screen shot"))
            self.assertEqual(mock_shot.call_count, 3)

        with patch.object(actions, "do_system", return_value=True) as mock_sys:
            self.assertTrue(actions.parse_and_run("volume up"))
            mock_sys.assert_called_with("vol_up")
            self.assertTrue(actions.parse_and_run("louder"))
            mock_sys.assert_called_with("vol_up")
            self.assertTrue(actions.parse_and_run("volume down"))
            mock_sys.assert_called_with("vol_down")
            self.assertTrue(actions.parse_and_run("quieter"))
            mock_sys.assert_called_with("vol_down")
            self.assertTrue(actions.parse_and_run("mute"))
            mock_sys.assert_called_with("mute")

        with patch.object(actions, "do_open_folder", return_value=True) as mock_folder:
            self.assertTrue(actions.parse_and_run("open downloads"))
            mock_folder.assert_called_with("downloads")
            self.assertTrue(actions.parse_and_run("downloads"))
            mock_folder.assert_called_with("downloads")

    def test_browser_downloads_never_reaches_network(self):
        with patch.object(actions, "do_browser_downloads", return_value=True) as mock_b_dl, \
             patch("actions.try_brain") as mock_brain, \
             patch("actions.try_jev_router") as mock_jev:
            self.assertTrue(actions.parse_and_run("browser downloads"))
            self.assertEqual(mock_b_dl.call_count, 1)
            mock_brain.assert_not_called()
            mock_jev.assert_not_called()

            self.assertTrue(actions.parse_and_run("show browser downloads"))
            self.assertEqual(mock_b_dl.call_count, 2)
            mock_brain.assert_not_called()
            mock_jev.assert_not_called()

        with patch.object(actions, "do_open_folder", return_value=True) as mock_folder, \
             patch.object(actions, "do_browser_downloads") as mock_b_dl:
            self.assertTrue(actions.parse_and_run("downloads"))
            mock_folder.assert_called_once_with("downloads")
            mock_b_dl.assert_not_called()

    def test_run_brain_browser_handles_downloads_op(self):
        with patch.object(actions, "do_browser_downloads", return_value=True) as mock_b_dl:
            actions._run_brain_browser({"op": "downloads"})
            mock_b_dl.assert_called_once()


class AskBackAnswerLoopTests(unittest.TestCase):
    """End-to-end hermetic verification of the ask-back question & answer-fulfillment loop."""

    def setUp(self):
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def tearDown(self):
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def test_copy_ask_back_and_reply_dictated_text(self):
        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.paste", return_value=""), \
             patch("verification.verify_clipboard", return_value=False), \
             patch("actions.speaker.say") as mock_say:
            res1 = actions.parse_and_run("copy this")
            self.assertTrue(res1)
            self.assertEqual(actions._PENDING_CONTEXT, "copy_target")
            mock_say.assert_called_with("Nothing was selected — select the text, or tell me what to copy.")

        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.copy") as mock_copy, \
             patch("actions.speaker.say") as mock_say:
            res2 = actions.parse_and_run("secret access key 999")
            self.assertTrue(res2)
            self.assertIsNone(actions._PENDING_CONTEXT)
            mock_copy.assert_called_with("secret access key 999")
            mock_say.assert_called_with("Copied")

    def test_copy_ask_back_and_reply_selection_retry(self):
        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.paste", return_value=""), \
             patch("verification.verify_clipboard", return_value=False), \
             patch("actions.speaker.say"):
            actions.parse_and_run("copy this")
            self.assertEqual(actions._PENDING_CONTEXT, "copy_target")

        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("verification.verify_clipboard", return_value=True), \
             patch("actions.speaker.say") as mock_say:
            res2 = actions.parse_and_run("this")
            self.assertTrue(res2)
            self.assertIsNone(actions._PENDING_CONTEXT)
            mock_hotkey.assert_called_with("ctrl", "c")
            mock_say.assert_called_with("Copied")

    def test_cut_ask_back_and_reply_dictated_text(self):
        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.paste", return_value=""), \
             patch("verification.verify_clipboard", return_value=False), \
             patch("actions.speaker.say"):
            actions.parse_and_run("cut this")
            self.assertEqual(actions._PENDING_CONTEXT, "cut_target")

        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.copy") as mock_copy, \
             patch("actions.speaker.say") as mock_say:
            res2 = actions.parse_and_run("my confidential token")
            self.assertTrue(res2)
            self.assertIsNone(actions._PENDING_CONTEXT)
            mock_copy.assert_called_with("my confidential token")
            mock_say.assert_called_with("Copied")

    def test_paste_ask_back_and_reply_dictated_text(self):
        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.paste", return_value=""), \
             patch("actions.speaker.say") as mock_say:
            res1 = actions.parse_and_run("paste this")
            self.assertTrue(res1)
            self.assertEqual(actions._PENDING_CONTEXT, "paste_target")
            mock_say.assert_called_with("Clipboard is empty — copy something first, or tell me what to paste.")

        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.copy") as mock_copy, \
             patch("pyperclip.paste", return_value="Hello World"):
            res2 = actions.parse_and_run("paste Hello World")
            self.assertTrue(res2)
            self.assertIsNone(actions._PENDING_CONTEXT)
            mock_copy.assert_called_with("Hello World")
            mock_hotkey.assert_called_with("ctrl", "v")

    def test_paste_ask_back_and_reply_retry(self):
        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.paste", return_value=""), \
             patch("actions.speaker.say"):
            actions.parse_and_run("paste")
            self.assertEqual(actions._PENDING_CONTEXT, "paste_target")

        with patch("actions.pyautogui.hotkey") as mock_hotkey, \
             patch("pyperclip.paste", return_value="Now Copied Text"):
            res2 = actions.parse_and_run("try again")
            self.assertTrue(res2)
            self.assertIsNone(actions._PENDING_CONTEXT)
            mock_hotkey.assert_called_with("ctrl", "v")

    def test_pending_question_cancellation(self):
        with patch("actions.pyautogui.hotkey"), \
             patch("pyperclip.paste", return_value=""), \
             patch("verification.verify_clipboard", return_value=False), \
             patch("actions.speaker.say"):
            actions.parse_and_run("copy this")
            self.assertEqual(actions._PENDING_CONTEXT, "copy_target")

        with patch("actions.speaker.say") as mock_say:
            res2 = actions.parse_and_run("never mind")
            self.assertTrue(res2)
            self.assertIsNone(actions._PENDING_CONTEXT)
            mock_say.assert_called_with("Cancelled.")

    def test_focus_reading_primitives_blocked_by_barrier(self):
        """Hermetic barrier must strictly prevent live desktop window focus leaks."""
        try:
            import win32gui
            with self.assertRaises(AssertionError) as ctx1:
                win32gui.GetForegroundWindow()
            self.assertIn("Hermetic test violation: win32gui.GetForegroundWindow", str(ctx1.exception))

            with self.assertRaises(AssertionError) as ctx2:
                win32gui.GetWindowText(123)
            self.assertIn("Hermetic test violation: win32gui.GetWindowText", str(ctx2.exception))
        except ImportError:
            pass

        try:
            import pygetwindow as gw
            with self.assertRaises(AssertionError) as ctx3:
                gw.getActiveWindow()
            self.assertIn("Hermetic test violation: pygetwindow.getActiveWindow", str(ctx3.exception))
        except ImportError:
            pass

    def test_whatsapp_resolution_does_not_open_notepad_whatsnew(self):
        """Verify 'open whatsapp' resolves to whatsapp: and never WhatsNew.txt / Notepad."""
        self.assertEqual(actions.resolve_app_name("whatsapp", fuzzy=True), "whatsapp")
        self.assertEqual(actions.resolve_app_name("whats", fuzzy=True), "whatsapp")
        with patch("os.startfile") as mock_start, \
             patch("speaker.say"):
            self.assertTrue(actions.do_open("whatsapp"))
            mock_start.assert_called_with("whatsapp:")

    def test_youtube_ordinal_selection_via_parse_and_run(self):
        """Verify 'play the second video' triggers ordinal selection, not a search query."""
        with patch.object(actions, "do_youtube_or_screen_select", return_value=True) as mock_sel, \
             patch.object(actions, "do_browser_go") as mock_go, \
             patch("speaker.say"):
            # Test 'play the second video'
            res = actions.parse_and_run("play the second video")
            self.assertTrue(res)
            mock_sel.assert_called_with("second", target="the second video card or thumbnail on screen")
            mock_go.assert_not_called()

            # Test 'play 2nd video'
            mock_sel.reset_mock()
            res2 = actions.parse_and_run("play 2nd video")
            self.assertTrue(res2)
            mock_sel.assert_called_with("2nd", target="the 2nd video card or thumbnail on screen")
            mock_go.assert_not_called()

            # Test 'click the 3rd video'
            mock_sel.reset_mock()
            res3 = actions.parse_and_run("click the 3rd video")
            self.assertTrue(res3)
            mock_sel.assert_called_with("3rd", target="the 3rd video card or thumbnail on screen")
            mock_go.assert_not_called()

    def test_paint_drawing_automation_and_ask_back(self):
        """Verify drawing automation in MS Paint, stroke generation, and ask-back context."""
        # 1. Stroke generation tests
        cx, cy = 500, 400
        rocket_strokes = actions.generate_strokes("rocket", cx, cy)
        self.assertTrue(len(rocket_strokes) >= 4)  # Fuselage, fins, porthole, flames
        star_strokes = actions.generate_strokes("star", cx, cy)
        self.assertTrue(len(star_strokes) >= 1)
        house_strokes = actions.generate_strokes("house", cx, cy)
        self.assertTrue(len(house_strokes) >= 4)  # Body, roof, door, window, chimney
        smile_strokes = actions.generate_strokes("smiley face", cx, cy)
        self.assertTrue(len(smile_strokes) >= 4)  # Head, eyes, smile

        # 2. Ask-back flow: 'draw something' -> asks back with 'draw_target' context
        with patch("actions.activate_app_window", return_value=True), \
             patch("actions.do_draw") as mock_draw, \
             patch("speaker.say"):
            actions.parse_and_run("draw something")
            self.assertEqual(actions.get_pending_question(), "What would you like me to draw?")
            self.assertEqual(actions._PENDING_CONTEXT, "draw_target")

            # Follow-up: user says 'rocket'
            actions.parse_and_run("rocket")
            mock_draw.assert_called_with("rocket")

        # 3. Direct draw command: 'draw a rocket in paint'
        with patch("actions.do_draw", return_value=True) as mock_draw2, \
             patch("speaker.say"):
            actions.parse_and_run("draw a rocket in paint")
            mock_draw2.assert_called_with("rocket")


if __name__ == "__main__":
    unittest.main()



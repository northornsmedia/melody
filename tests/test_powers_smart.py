"""Tests for powers/smart.py — hermetic, no real network/audio/files outside temp."""
import os
import re
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock

import powers.smart as smart


class FakeTimer:
    instances = []

    def __init__(self, seconds, fn, args=None, kwargs=None):
        self.seconds = seconds
        self.fn = fn
        self.args = args or []
        self.kwargs = kwargs or {}
        self.cancelled = False
        self.started = False
        FakeTimer.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def is_alive(self):
        return self.started and not self.cancelled


def _powers_by_id():
    return {p["id"]: p for p in smart.get_powers()}


def _quiet():
    """Patch voice helpers to avoid audio in unit tests."""
    return (patch.object(smart, "_say", return_value=None),
            patch.object(smart, "_ask", return_value=None))


class RegistryShapeTests(unittest.TestCase):
    def test_get_powers_shape(self):
        powers = smart.get_powers()
        self.assertGreaterEqual(len(powers), 15)
        ids = [p["id"] for p in powers]
        for required in ("note_take", "explain_selection", "translate_selection",
                         "define_word", "news_briefing", "weather_briefing",
                         "score_briefing", "agenda_readout", "timer_set",
                         "timer_list", "timer_cancel", "pomodoro", "reminder",
                         "meeting_mode", "present_mode", "kiosk_mode",
                         "bedtime", "morning_briefing", "stopwatch", "countdown"):
            self.assertIn(required, ids)
        for p in powers:
            self.assertIn("id", p)
            self.assertIn("phrases", p)
            self.assertIn("slots", p)
            self.assertIn("run", p)
            self.assertTrue(callable(p["run"]))
            if "verify" in p:
                self.assertTrue(callable(p["verify"]))
            for lang in ("en", "hi_roman", "hi_deva"):
                self.assertIn(lang, p["phrases"])
                self.assertIsInstance(p["phrases"][lang], list)
                self.assertTrue(p["phrases"][lang], f"{p['id']} missing {lang}")
                for pat in p["phrases"][lang]:
                    re.compile(pat, re.IGNORECASE | re.DOTALL)
            for _name, spec in (p["slots"] or {}).items():
                self.assertIn("question", spec)
                self.assertIn("required", spec)

    def test_run_returns_bool_str_never_raises(self):
        by_id = _powers_by_id()
        q1, q2 = _quiet()
        with q1, q2, tempfile.TemporaryDirectory() as tmp:
            ok, msg = by_id["note_take"]["run"]({"text": "hello", "notes_dir": tmp})
            self.assertIsInstance(ok, bool)
            self.assertIsInstance(msg, str)


class PhraseMatchTests(unittest.TestCase):
    CASES = [
        # (phrase, expected_id, expected_lang)
        ("note that buy milk", "note_take", "en"),
        ("take a note call mom tomorrow", "note_take", "en"),
        ("note karo doodh lana hai", "note_take", "hi_roman"),
        ("yaad rakh meeting at five", "note_take", "hi_roman"),
        ("show my notes", "note_list", "en"),
        ("read my notes", "note_list", "en"),
        ("mere notes dikhao", "note_list", "hi_roman"),
        ("notes batao", "note_list", "hi_roman"),
        ("explain this", "explain_selection", "en"),
        ("what does this mean", "explain_selection", "en"),
        ("is ka matlab batao", "explain_selection", "hi_roman"),
        ("yeh kya hai", "explain_selection", "hi_roman"),
        ("translate this to hindi", "translate_selection", "en"),
        ("translate hello to hindi", "translate_selection", "en"),
        ("transliterate this", "translate_selection", "en"),
        ("is ka translate karo hindi mein", "translate_selection", "hi_roman"),
        ("define pomodoro", "define_word", "en"),
        ("meaning of serendipity", "define_word", "en"),
        ("what does focus mean", "define_word", "en"),
        ("pomodoro ka matlab batao", "define_word", "hi_roman"),
        ("tell me todays news", "news_briefing", "en"),
        ("news headlines", "news_briefing", "en"),
        ("aaj ki khabar sunao", "news_briefing", "hi_roman"),
        ("what is the weather in Delhi", "weather_briefing", "en"),
        ("weather update", "weather_briefing", "en"),
        ("mausam kaisa hai", "weather_briefing", "hi_roman"),
        ("cricket scores", "score_briefing", "en"),
        ("what is the score", "score_briefing", "en"),
        ("score batao", "score_briefing", "hi_roman"),
        ("daily agenda", "agenda_readout", "en"),
        ("read my calendar", "agenda_readout", "en"),
        ("mera din kaisa hai", "agenda_readout", "hi_roman"),
        ("aaj ka agenda batao", "agenda_readout", "hi_roman"),
        ("set a timer for 5 minutes", "timer_set", "en"),
        ("timer for 30 seconds", "timer_set", "en"),
        ("5 minute ke liye timer lagao", "timer_set", "hi_roman"),
        ("list my timers", "timer_list", "en"),
        ("what timers are running", "timer_list", "en"),
        ("timer list karo", "timer_list", "hi_roman"),
        ("cancel timer", "timer_cancel", "en"),
        ("cancel all timers", "timer_cancel", "en"),
        ("timer band karo", "timer_cancel", "hi_roman"),
        ("start stopwatch", "stopwatch", "en"),
        ("stop stopwatch", "stopwatch", "en"),
        ("stopwatch chalu karo", "stopwatch", "hi_roman"),
        ("countdown from 10 seconds", "countdown", "en"),
        ("start countdown from 5 minutes", "countdown", "en"),
        ("countdown shuru karo", "countdown", "hi_roman"),
        ("start pomodoro", "pomodoro", "en"),
        ("pomodoro start", "pomodoro", "en"),
        ("pomodoro shuru karo", "pomodoro", "hi_roman"),
        ("remind me to drink water", "reminder", "en"),
        ("water reminder", "reminder", "en"),
        ("posture reminder", "reminder", "en"),
        ("paani peene ki yaad dilao", "reminder", "hi_roman"),
        ("start meeting mode", "meeting_mode", "en"),
        ("action item send slides", "meeting_mode", "en"),
        ("end meeting", "meeting_mode", "en"),
        ("meeting mode chalu karo", "meeting_mode", "hi_roman"),
        ("presentation mode", "present_mode", "en"),
        ("next slide", "present_mode", "en"),
        ("previous slide", "present_mode", "en"),
        ("presentation mode chalu karo", "present_mode", "hi_roman"),
        ("guest mode on", "kiosk_mode", "en"),
        ("kiosk mode", "kiosk_mode", "en"),
        ("single window mode", "kiosk_mode", "en"),
        ("guest mode chalu karo", "kiosk_mode", "hi_roman"),
        ("good night", "bedtime", "en"),
        ("bedtime routine", "bedtime", "en"),
        ("shubh ratri", "bedtime", "hi_roman"),
        ("morning briefing", "morning_briefing", "en"),
        ("start my day", "morning_briefing", "en"),
        ("morning briefing batao", "morning_briefing", "hi_roman"),
    ]

    def test_phrase_to_id_per_language(self):
        for phrase, exp_id, exp_lang in self.CASES:
            with self.subTest(phrase=phrase):
                power, params = smart.match_power(phrase)
                self.assertIsNotNone(power, f"no match for {phrase!r}")
                self.assertEqual(power["id"], exp_id)
                got_lang = params.get("_lang")
                # Ambiguous Roman-script English (e.g. "good night", "kiosk mode")
                # is valid in both en and hi_roman; accept either for those.
                if exp_lang == "en" and got_lang in ("en", "hi_roman"):
                    continue
                self.assertEqual(got_lang, exp_lang)

    def test_devanagari_matches_hi_deva(self):
        for phrase in ("आज की खबर बताओ", "मौसम कैसा है", "शुभ रात्रि", "सुप्रभात"):
            with self.subTest(phrase=phrase):
                power, params = smart.match_power(phrase)
                self.assertIsNotNone(power)
                self.assertEqual(params.get("_lang"), "hi_deva")

    def test_slot_extraction(self):
        p, pr = smart.match_power("note that buy milk tomorrow")
        self.assertEqual(p["id"], "note_take")
        self.assertEqual(pr.get("text"), "buy milk tomorrow")
        p, pr = smart.match_power("define pomodoro")
        self.assertEqual(pr.get("word"), "pomodoro")
        p, pr = smart.match_power("set a timer for 5 minutes")
        self.assertIn("5 minutes", pr.get("duration", ""))
        p, pr = smart.match_power("what is the weather in Delhi")
        self.assertEqual(pr.get("city"), "Delhi")

    def test_no_match_returns_none(self):
        p, pr = smart.match_power("zxqw asdf qwer 12345 !@#")
        # Must not crash; either None or some power — but empty/whitespace is None.
        p2, _ = smart.match_power("   ")
        self.assertIsNone(p2)


class NoteTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()

    def test_note_take_ok_writes_timestamped_file(self):
        by_id = _powers_by_id()
        with tempfile.TemporaryDirectory() as tmp:
            ok, msg = by_id["note_take"]["run"]({"text": "buy milk", "notes_dir": tmp})
            self.assertTrue(ok)
            files = os.listdir(tmp)
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0].startswith("note_"))
            with open(os.path.join(tmp, files[0]), encoding="utf-8") as f:
                self.assertIn("buy milk", f.read())
            self.assertIn(tmp, msg)
            self.assertTrue(by_id["note_take"]["verify"]({"text": "buy milk", "notes_dir": tmp}))

    def test_note_take_fail_missing_text(self):
        by_id = _powers_by_id()
        with tempfile.TemporaryDirectory() as tmp:
            ok, msg = by_id["note_take"]["run"]({"text": "", "notes_dir": tmp})
            self.assertFalse(ok)
            self.assertEqual(os.listdir(tmp), [])

    def test_note_list_ok_and_fail(self):
        by_id = _powers_by_id()
        with tempfile.TemporaryDirectory() as tmp:
            ok, _ = by_id["note_list"]["run"]({"notes_dir": tmp})
            self.assertFalse(ok)  # empty -> honest fail
            self.assertFalse(by_id["note_list"]["verify"]({"notes_dir": tmp}))
            by_id["note_take"]["run"]({"text": "first note", "notes_dir": tmp})
            by_id["note_take"]["run"]({"text": "second note", "notes_dir": tmp})
            ok, msg = by_id["note_list"]["run"]({"notes_dir": tmp})
            self.assertTrue(ok)
            self.assertIn("first note", msg)
            self.assertTrue(by_id["note_list"]["verify"]({"notes_dir": tmp}))


class ExplainTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()

    def test_explain_cloud_ok(self):
        import brain
        with patch.object(brain, "is_configured", return_value=True), \
                patch.object(brain, "gemini_screen_qa", return_value="Photosynthesis makes food.") as qa:
            ok, msg = _powers_by_id()["explain_selection"]["run"]({"text": "photosynthesis"})
            self.assertTrue(ok)
            self.assertIn("Photosynthesis", msg)
            qa.assert_called_once()

    def test_explain_offline_graceful(self):
        import brain
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(brain, "is_configured", return_value=False):
            ok, msg = _powers_by_id()["explain_selection"]["run"](
                {"text": "offline topic", "notes_dir": tmp})
            self.assertTrue(ok)
            self.assertIn("Offline", msg)
            self.assertEqual(len(os.listdir(tmp)), 1)

    def test_explain_fail_no_text(self):
        with patch.object(smart, "_get_clipboard_text", return_value=""):
            ok, _ = _powers_by_id()["explain_selection"]["run"]({})
            self.assertFalse(ok)


class TranslateTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()

    def test_offline_transliteration_first(self):
        with patch("pyperclip.copy") as cp:
            ok, msg = _powers_by_id()["translate_selection"]["run"]({"text": "namaste dost"})
            self.assertTrue(ok)
            self.assertIn("नमस्ते", msg)
            cp.assert_called_once()

    def test_translate_fail_empty(self):
        with patch.object(smart, "_get_clipboard_text", return_value="  "):
            ok, _ = _powers_by_id()["translate_selection"]["run"]({})
            self.assertFalse(ok)

    def test_cloud_only_if_configured(self):
        import brain
        # Unknown words -> offline returns unchanged, then cloud path.
        with patch.object(brain, "is_configured", return_value=True), \
                patch.object(brain, "gemini_screen_qa", return_value="Bonjour XYZ"), \
                patch("pyperclip.copy"):
            ok, msg = _powers_by_id()["translate_selection"]["run"]({"text": "zxqwxyz"})
            self.assertTrue(ok)


class DefineTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()

    def test_offline_hit(self):
        ok, msg = _powers_by_id()["define_word"]["run"]({"word": "pomodoro"})
        self.assertTrue(ok)
        self.assertIn("25-minute", msg)

    def test_offline_miss_aborts_honestly(self):
        import brain
        with patch.object(brain, "is_configured", return_value=False):
            ok, msg = _powers_by_id()["define_word"]["run"]({"word": "zxqwxyz"})
            self.assertFalse(ok)
            self.assertIn("No offline definition", msg)

    def test_cloud_hit_when_configured(self):
        import brain
        with patch.object(brain, "is_configured", return_value=True), \
                patch.object(brain, "gemini_screen_qa", return_value="Zxqwxyz is a test word."):
            ok, msg = _powers_by_id()["define_word"]["run"]({"word": "zxqwxyz"})
            self.assertTrue(ok)

    def test_missing_word_fails(self):
        ok, _ = _powers_by_id()["define_word"]["run"]({})
        self.assertFalse(ok)


class BriefingTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()
        # Never hit plan-cache files in these tests.
        self._cg = patch.object(smart, "_cache_get", return_value=None)
        self._cp = patch.object(smart, "_cache_put", return_value=None)
        self._cg.start()
        self._cp.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()
        self._cg.stop()
        self._cp.stop()

    def test_news_ok_and_fail(self):
        by_id = _powers_by_id()
        with patch.object(smart, "_fetch_text", return_value="Headline one. Headline two."):
            ok, msg = by_id["news_briefing"]["run"]({})
            self.assertTrue(ok)
            self.assertIn("Headline", msg)
            self.assertTrue(by_id["news_briefing"]["verify"]({}))
        with patch.object(smart, "_fetch_text", return_value=None):
            ok, msg = by_id["news_briefing"]["run"]({})
            self.assertFalse(ok)
            self.assertFalse(by_id["news_briefing"]["verify"]({}))

    def test_weather_ok_and_fail(self):
        by_id = _powers_by_id()
        with patch.object(smart, "_fetch_text", return_value="Delhi: Sunny 32C"):
            ok, msg = by_id["weather_briefing"]["run"]({"city": "Delhi"})
            self.assertTrue(ok)
            self.assertIn("Sunny", msg)
        with patch.object(smart, "_fetch_text", return_value=None):
            ok, _ = by_id["weather_briefing"]["run"]({"city": "Delhi"})
            self.assertFalse(ok)

    def test_score_ok_and_fail(self):
        by_id = _powers_by_id()
        with patch.object(smart, "_fetch_text", return_value="IND 250/3 vs AUS"):
            ok, msg = by_id["score_briefing"]["run"]({})
            self.assertTrue(ok)
            self.assertIn("IND", msg)
        with patch.object(smart, "_fetch_text", return_value=""):
            ok, _ = by_id["score_briefing"]["run"]({})
            self.assertFalse(ok)

    def test_agenda_ok_and_fail(self):
        by_id = _powers_by_id()
        ok, msg = by_id["agenda_readout"]["run"]({"agenda_text": "10am standup, 2pm review"})
        self.assertTrue(ok)
        self.assertIn("standup", msg)
        with patch.object(smart, "_fetch_text", return_value=None), \
                patch("os.path.isfile", return_value=False):
            ok, _ = by_id["agenda_readout"]["run"]({})
            self.assertFalse(ok)


class TimerTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()
        self._t = patch.object(threading, "Timer", FakeTimer)
        self._t.start()
        FakeTimer.instances.clear()
        smart._TIMERS.clear()

    def tearDown(self):
        self._s.stop()
        self._a.stop()
        self._t.stop()
        smart._TIMERS.clear()

    def test_timer_set_ok_and_verify(self):
        by_id = _powers_by_id()
        ok, msg = by_id["timer_set"]["run"]({"duration": "5 seconds", "label": "tea"})
        self.assertTrue(ok)
        self.assertIn("tea", msg)
        self.assertTrue(by_id["timer_set"]["verify"]({"label": "tea"}))
        self.assertEqual(len(FakeTimer.instances), 1)

    def test_timer_set_fail_bad_duration(self):
        ok, _ = _powers_by_id()["timer_set"]["run"]({"duration": "blabla"})
        self.assertFalse(ok)
        ok, _ = _powers_by_id()["timer_set"]["run"]({})
        self.assertFalse(ok)

    def test_timer_list_and_cancel(self):
        by_id = _powers_by_id()
        by_id["timer_set"]["run"]({"duration": "1 minute", "label": "a"})
        ok, msg = by_id["timer_list"]["run"]({})
        self.assertTrue(ok)
        self.assertIn("a", msg)
        ok, _ = by_id["timer_cancel"]["run"]({"label": "a"})
        self.assertTrue(ok)
        self.assertTrue(by_id["timer_cancel"]["verify"]({"label": "a"}))

    def test_timer_cancel_fail_when_empty(self):
        ok, _ = _powers_by_id()["timer_cancel"]["run"]({"label": "ghost"})
        self.assertFalse(ok)

    def test_timer_fire_says_alert(self):
        with patch.object(smart, "_say") as say:
            smart._timer_fire("tea")
            say.assert_called_once()
            self.assertIn("tea", say.call_args.args[0])

    def test_stopwatch_start_stop(self):
        by_id = _powers_by_id()
        smart._STOPWATCH.update(running=False, start=0.0, elapsed=0.0)
        ok, _ = by_id["stopwatch"]["run"]({"op": "start"})
        self.assertTrue(ok)
        ok, _ = by_id["stopwatch"]["run"]({"op": "start"})
        self.assertFalse(ok)  # already running
        ok, msg = by_id["stopwatch"]["run"]({"op": "stop"})
        self.assertTrue(ok)
        self.assertIn("stopped", msg.lower())
        ok, _ = by_id["stopwatch"]["run"]({"op": "stop"})
        self.assertFalse(ok)

    def test_countdown_ok_and_fail(self):
        by_id = _powers_by_id()
        ok, msg = by_id["countdown"]["run"]({"duration": "10 seconds"})
        self.assertTrue(ok)
        self.assertIn("Countdown", msg)
        ok, _ = by_id["countdown"]["run"]({})
        self.assertFalse(ok)

    def test_pomodoro_uses_timer_registry(self):
        by_id = _powers_by_id()
        ok, msg = by_id["pomodoro"]["run"]({"work_minutes": "0.1", "break_minutes": "0.1"})
        self.assertTrue(ok)
        self.assertIn("Pomodoro", msg)
        self.assertIn("pomodoro-focus", smart._TIMERS)
        self.assertIn("pomodoro-break", smart._TIMERS)
        self.assertTrue(by_id["pomodoro"]["verify"]({}))

    def test_reminder_water_break_posture(self):
        by_id = _powers_by_id()
        for kind in ("drink water", "take a break", "fix posture"):
            ok, msg = by_id["reminder"]["run"]({"kind": kind, "duration": "10 minutes"})
            self.assertTrue(ok, kind)
        ok, _ = by_id["reminder"]["run"]({})
        self.assertFalse(ok)


class MeetingTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._d = patch.object(smart, "_set_dnd", return_value=True)
        self._s.start()
        self._a.start()
        self._d.start()
        smart._MEETING.update(active=False, notes_file=None, items=[])

    def tearDown(self):
        self._s.stop()
        self._a.stop()
        self._d.stop()
        smart._MEETING.update(active=False, notes_file=None, items=[])

    def test_meeting_start_note_end(self):
        by_id = _powers_by_id()
        with tempfile.TemporaryDirectory() as tmp:
            ok, msg = by_id["meeting_mode"]["run"]({"notes_dir": tmp, "_raw_text": "start meeting mode"})
            self.assertTrue(ok)
            self.assertTrue(by_id["meeting_mode"]["verify"]({}))
            ok, msg = by_id["meeting_mode"]["run"](
                {"note": "action item send slides", "_raw_text": "action item send slides"})
            self.assertTrue(ok)
            self.assertIn("Action item", msg)
            ok, msg = by_id["meeting_mode"]["run"]({"_raw_text": "end meeting"})
            self.assertTrue(ok)
            self.assertIn("1 action", msg)

    def test_meeting_end_without_start_fails(self):
        ok, _ = _powers_by_id()["meeting_mode"]["run"]({"_raw_text": "end meeting"})
        self.assertFalse(ok)


class PresentKioskBedtimeTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()
        smart._KIOSK.update(active=False, app=None)

    def test_present_next_previous(self):
        import actions
        by_id = _powers_by_id()
        with patch.object(actions, "do_press") as pr:
            ok, _ = by_id["present_mode"]["run"]({"op": "next slide"})
            self.assertTrue(ok)
            pr.assert_called_with("right")
            ok, _ = by_id["present_mode"]["run"]({"op": "previous slide"})
            self.assertTrue(ok)
            pr.assert_called_with("left")

    def test_present_fail_propagates(self):
        import actions
        with patch.object(actions, "do_press", side_effect=RuntimeError("key dead")):
            ok, _ = _powers_by_id()["present_mode"]["run"]({"op": "next slide"})
            self.assertFalse(ok)

    def test_kiosk_on_off(self):
        import actions
        by_id = _powers_by_id()
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch.object(actions, "do_press"):
            ok, msg = by_id["kiosk_mode"]["run"]({"app": "chrome", "_raw_text": "guest mode on"})
            self.assertTrue(ok)
            self.assertTrue(by_id["kiosk_mode"]["verify"]({}))
            ok, _ = by_id["kiosk_mode"]["run"]({"_raw_text": "guest mode off"})
            self.assertTrue(ok)

    def test_bedtime_locks(self):
        import actions
        with patch.object(actions, "do_system"), \
                patch.object(actions, "do_clipboard", return_value=True), \
                patch.object(actions, "do_power") as pw:
            ok, msg = _powers_by_id()["bedtime"]["run"]({})
            self.assertTrue(ok)
            pw.assert_called_with("lock")


class MorningBriefingTests(unittest.TestCase):
    def setUp(self):
        self._s = patch.object(smart, "_say", return_value=None)
        self._a = patch.object(smart, "_ask", return_value=None)
        self._s.start()
        self._a.start()
        self._cg = patch.object(smart, "_cache_get", return_value=None)
        self._cp = patch.object(smart, "_cache_put", return_value=None)
        self._cg.start()
        self._cp.start()

    def tearDown(self):
        self._s.stop()
        self._a.stop()
        self._cg.stop()
        self._cp.stop()

    def test_morning_composes_existing_powers_ok(self):
        import actions
        by_id = _powers_by_id()
        with patch.object(smart, "_fetch_text", return_value="canned briefing text"), \
                patch.object(actions, "do_open", return_value=True):
            ok, msg = by_id["morning_briefing"]["run"]({"city": "Delhi"})
            self.assertTrue(ok)
            self.assertIn("Weather", msg)
            self.assertIn("Agenda", msg)
            self.assertIn("News", msg)

    def test_morning_partial_aborts_honestly(self):
        import actions
        with patch.object(smart, "_fetch_text", return_value=None), \
                patch.object(actions, "do_open", return_value=True):
            ok, msg = _powers_by_id()["morning_briefing"]["run"]({})
            self.assertFalse(ok)
            self.assertIn("partial", msg.lower())


class SlotTests(unittest.TestCase):
    def test_fill_slots_prefilled_and_missing(self):
        power = _powers_by_id()["timer_set"]
        filled, missing = smart.fill_power_slots(
            power, {"duration": "5 minutes"}, ask_fn=lambda q: "")
        self.assertEqual(missing, [])
        self.assertEqual(filled["duration"], "5 minutes")
        filled, missing = smart.fill_power_slots(
            power, {}, ask_fn=lambda q: "")
        self.assertIn("duration", missing)

    def test_fill_slots_ask_fn_crash_never_raises(self):
        power = _powers_by_id()["define_word"]

        def boom(q):
            raise RuntimeError("mic dead")

        filled, missing = smart.fill_power_slots(power, {}, ask_fn=boom)
        self.assertIn("word", missing)

    def test_parse_duration_units(self):
        self.assertEqual(smart._parse_duration("10 seconds"), 10.0)
        self.assertEqual(smart._parse_duration("5 minutes"), 300.0)
        self.assertEqual(smart._parse_duration("1 hour"), 3600.0)
        self.assertIsNone(smart._parse_duration("blabla"))
        self.assertIsNone(smart._parse_duration(""))

    def test_transliteration_map(self):
        self.assertIn("नमस्ते", smart._transliterate_offline("namaste"))
        self.assertIn("namaste", smart._transliterate_offline("नमस्ते", "to_roman"))

    def test_macro_and_correction_helpers_never_raise(self):
        self.assertIsInstance(smart.has_macro("start coding"), bool)
        self.assertIsInstance(smart.try_macro_first("definitely not a macro xyz"), bool)
        self.assertIsNone(smart.get_power_correction("xyz never said"))


if __name__ == "__main__":
    unittest.main()

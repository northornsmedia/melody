"""Hermetic tests for powers/media.py — media gap-fill pack only.

Basic play/pause/next/YouTube controls already live in actions.py and are
deliberately NOT duplicated here; these tests lock that boundary.
All OS touchpoints are mocked (actions.do_*, threading.Timer).
"""
import re
import unittest
from unittest.mock import patch

import actions
from powers import media as mpowers


def _by_id(pid):
    for p in mpowers.get_powers():
        if p["id"] == pid:
            return p
    raise AssertionError(f"power {pid!r} missing")


def _run(pid, params=None):
    return _by_id(pid)["run"](params or {})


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


class PowerTableTests(unittest.TestCase):
    def setUp(self):
        mpowers.clear_queue_for_tests()
        mpowers._clear_sleep_timers_for_tests()
        FakeTimer.instances.clear()

    def tearDown(self):
        mpowers.clear_queue_for_tests()
        mpowers._clear_sleep_timers_for_tests()
        FakeTimer.instances.clear()
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def test_shape_and_unique_ids(self):
        powers = mpowers.get_powers()
        self.assertGreaterEqual(len(powers), 5)
        ids = [p["id"] for p in powers]
        self.assertEqual(len(ids), len(set(ids)))
        for required in ("play-song-by-name", "lyrics-lookup", "queue-add",
                         "podcast-control", "now-playing"):
            self.assertIn(required, ids)
        for p in powers:
            self.assertIn("id", p)
            self.assertIn("phrases", p)
            self.assertIn("slots", p)
            self.assertIn("run", p)
            self.assertTrue(callable(p["run"]))
            for lang in ("en", "hi_roman", "hi_deva"):
                self.assertIn(lang, p["phrases"], f"{p['id']} missing {lang}")
                self.assertTrue(p["phrases"][lang], f"{p['id']} empty {lang}")
                for pat in p["phrases"][lang]:
                    re.compile(pat)  # must be valid regex
            for name, spec in (p["slots"] or {}).items():
                self.assertIn("question", spec, f"{p['id']}/{name}")
                self.assertIn("required", spec, f"{p['id']}/{name}")
            if "verify" in p and p["verify"] is not None:
                self.assertTrue(callable(p["verify"]))

    def test_no_duplicate_of_basic_controls(self):
        ids = {p["id"] for p in mpowers.get_powers()}
        for forbidden in ("play_pause", "play-pause", "next_track", "next-track",
                          "prev_track", "youtube_control", "system",
                          "volume", "vol_up", "per-app-volume"):
            self.assertNotIn(forbidden, ids)
        # Bare basic controls must NOT be claimed by gap powers.
        for utter in ("play", "pause", "next", "previous",
                      "gaana chalao", "song bajao",
                      "गाना चलाओ", "volume badhao", "skip ad"):
            self.assertIsNone(mpowers.match_power(utter),
                              f"gap power wrongly claims {utter!r}")

    def test_match_unknown_and_empty(self):
        self.assertIsNone(mpowers.match_power(""))
        self.assertIsNone(mpowers.match_power("   "))
        self.assertIsNone(mpowers.match_power("scramble eggs for breakfast"))
        self.assertIsNone(mpowers.match_power_id("scramble eggs"))


class PhraseMatchingTests(unittest.TestCase):
    def test_english(self):
        cases = {
            "play Kesariya on Spotify": "play-song-by-name",
            "play Believer on YouTube": "play-song-by-name",
            "listen to Tum Hi Ho on Spotify": "play-song-by-name",
            "show lyrics for Kesariya": "lyrics-lookup",
            "what are the lyrics for Believer": "lyrics-lookup",
            "lyrics for current song": "lyrics-lookup",
            "add Kesariya to queue": "queue-add",
            "play Kesariya next": "queue-add",
            "show queue": "queue-add",
            "what's next": "queue-add",
            "skip 30 seconds forward": "podcast-control",
            "rewind 30 seconds": "podcast-control",
            "forward 30 seconds": "podcast-control",
            "speed up podcast": "podcast-control",
            "slow down audiobook": "podcast-control",
            "set sleep timer for 10 minutes": "podcast-control",
            "stop playing in 15 minutes": "podcast-control",
            "what's playing": "now-playing",
            "what song is this": "now-playing",
            "now playing": "now-playing",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(mpowers.match_power_id(utter), pid)

    def test_hinglish_roman(self):
        cases = {
            "Kesariya gaana chalao": "play-song-by-name",
            "Tum Hi Ho song bajao Spotify par": "play-song-by-name",
            "Spotify par Kesariya chalao": "play-song-by-name",
            "Kesariya ke lyrics dikhao": "lyrics-lookup",
            "current song ke lyrics batao": "lyrics-lookup",
            "Kesariya ko queue mein add karo": "queue-add",
            "queue dikhao": "queue-add",
            "next gaana kya hai": "queue-add",
            "podcast ko 30 second aage karo": "podcast-control",
            "podcast ko 30 second piche karo": "podcast-control",
            "podcast ki speed badhao": "podcast-control",
            "podcast ki speed kam karo": "podcast-control",
            "10 minute mein band karo": "podcast-control",
            "kaun sa gaana baj raha hai": "now-playing",
            "kya baj raha hai": "now-playing",
            "abhi kaun sa gaana chal raha hai": "now-playing",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(mpowers.match_power_id(utter), pid)

    def test_hindi_devanagari(self):
        cases = {
            "केसरिया गाना चलाओ": "play-song-by-name",
            "स्पॉटिफाई पर केसरिया चलाओ": "play-song-by-name",
            "केसरिया के लिरिक्स दिखाओ": "lyrics-lookup",
            "मौजूदा गाने के बोल बताओ": "lyrics-lookup",
            "केसरिया को क्यू में ऐड करो": "queue-add",
            "क्यू दिखाओ": "queue-add",
            "अगला गाना क्या है": "queue-add",
            "पॉडकास्ट को 30 सेकंड आगे करो": "podcast-control",
            "पॉडकास्ट को 30 सेकंड पीछे करो": "podcast-control",
            "पॉडकास्ट की स्पीड बढ़ाओ": "podcast-control",
            "पॉडकास्ट की स्पीड कम करो": "podcast-control",
            "10 मिनट में बंद करो": "podcast-control",
            "कौन सा गाना बज रहा है": "now-playing",
            "क्या बज रहा है": "now-playing",
            "अभी क्या चल रहा है": "now-playing",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(mpowers.match_power_id(utter), pid)


class PlaySongTests(unittest.TestCase):
    def setUp(self):
        mpowers.clear_queue_for_tests()
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def tearDown(self):
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def test_spotify_ok(self):
        with patch.object(actions, "do_searchable_app", return_value=True) as sea, \
                patch.object(actions, "do_say"):
            ok, msg = _run("play-song-by-name",
                           {"song": "Kesariya", "service": "spotify"})
            self.assertTrue(ok)
            sea.assert_called_once_with("spotify", "Kesariya")
            self.assertIn("Spotify", msg)

    def test_spotify_fallback_to_youtube(self):
        with patch.object(actions, "do_searchable_app", return_value=False), \
                patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_say"):
            ok, msg = _run("play-song-by-name",
                           {"song": "Kesariya", "service": "spotify"})
            self.assertTrue(ok)
            go.assert_called_once()
            self.assertIn("youtube.com", go.call_args[0][0].lower())
            self.assertIn("YouTube", msg)

    def test_youtube_ok(self):
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_say"):
            ok, msg = _run("play-song-by-name",
                           {"song": "Believer", "service": "youtube"})
            self.assertTrue(ok)
            self.assertIn("Believer", go.call_args[0][0])
            self.assertIn("YouTube", msg)

    def test_youtube_fail(self):
        with patch.object(actions, "do_browser_go",
                          side_effect=RuntimeError("net down")):
            ok, msg = _run("play-song-by-name",
                           {"song": "Believer", "service": "youtube"})
            self.assertFalse(ok)
            self.assertTrue(msg)

    def test_missing_song_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("play-song-by-name", {"service": "spotify"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("song", msg.lower())

    def test_ambiguity_asks_service(self):
        # Song given but service unset/ambiguous -> ask, do NOT play.
        with patch.object(actions, "ask_user") as ask, \
                patch.object(actions, "do_searchable_app") as sea, \
                patch.object(actions, "do_browser_go") as go:
            ok, msg = _run("play-song-by-name", {"song": "Kesariya"})
            self.assertFalse(ok)
            ask.assert_called_once()
            args, kwargs = ask.call_args
            joined = (args[0] if args else "") + str(kwargs.get("context", ""))
            self.assertIn("Spotify", args[0])
            self.assertIn("YouTube", args[0])
            sea.assert_not_called()
            go.assert_not_called()
            self.assertIn("service", msg.lower())

    def test_verify_play_song(self):
        verify = _by_id("play-song-by-name").get("verify")
        self.assertTrue(callable(verify))
        with patch.object(actions, "do_searchable_app", return_value=True), \
                patch.object(actions, "do_say"):
            _run("play-song-by-name", {"song": "Kesariya", "service": "spotify"})
        self.assertTrue(verify({"song": "Kesariya"}))
        self.assertFalse(verify({}))


class LyricsTests(unittest.TestCase):
    def setUp(self):
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def tearDown(self):
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def test_explicit_song_ok(self):
        with patch.object(actions, "do_browser_search") as search, \
                patch.object(actions, "do_say"):
            ok, msg = _run("lyrics-lookup", {"song": "Kesariya"})
            self.assertTrue(ok)
            search.assert_called_once_with("Kesariya lyrics")
            self.assertIn("Kesariya", msg)

    def test_current_song_fallback_ok(self):
        try:
            actions.SESSION.update(media="Tum Hi Ho")
        except Exception:
            pass
        with patch.object(actions, "do_browser_search") as search, \
                patch.object(actions, "do_say"):
            ok, msg = _run("lyrics-lookup", {})
            self.assertTrue(ok)
            search.assert_called_once_with("Tum Hi Ho lyrics")
            self.assertIn("Tum Hi Ho", msg)

    def test_search_fail(self):
        with patch.object(actions, "do_browser_search",
                          side_effect=RuntimeError("no browser")):
            self.assertFalse(_run("lyrics-lookup", {"song": "Kesariya"})[0])

    def test_missing_everywhere_asks(self):
        with patch.object(actions, "get_active_window_title", return_value=""), \
                patch.object(actions, "ask_user") as ask:
            ok, msg = _run("lyrics-lookup", {})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("lyric", msg.lower())


class QueueTests(unittest.TestCase):
    def setUp(self):
        mpowers.clear_queue_for_tests()
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def tearDown(self):
        mpowers.clear_queue_for_tests()
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def test_add_ok(self):
        with patch.object(actions, "do_say"):
            ok, msg = _run("queue-add", {"song": "Kesariya"})
            self.assertTrue(ok)
            self.assertIn("Kesariya", msg)
            self.assertIn("Kesariya", list(mpowers._QUEUE))

    def test_add_missing_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("queue-add", {"action": "add"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("queue", msg.lower())

    def test_list_ok_empty_and_filled(self):
        with patch.object(actions, "do_say"):
            ok, msg = _run("queue-add", {"action": "list"})
            self.assertTrue(ok)
            self.assertIn("empty", msg.lower())
            _run("queue-add", {"song": "A"})
            _run("queue-add", {"song": "B"})
            ok2, msg2 = _run("queue-add", {"action": "list"})
            self.assertTrue(ok2)
            self.assertIn("A", msg2)
            self.assertIn("B", msg2)

    def test_next_ok_and_empty_fail(self):
        with patch.object(actions, "do_say"):
            self.assertFalse(_run("queue-add", {"action": "next"})[0])
            _run("queue-add", {"song": "First"})
            _run("queue-add", {"song": "Second"})
            ok, msg = _run("queue-add", {"action": "next"})
            self.assertTrue(ok)
            self.assertIn("First", msg)
            self.assertNotIn("First", list(mpowers._QUEUE))


class PodcastTests(unittest.TestCase):
    def setUp(self):
        mpowers._clear_sleep_timers_for_tests()
        FakeTimer.instances.clear()

    def tearDown(self):
        mpowers._clear_sleep_timers_for_tests()
        FakeTimer.instances.clear()

    def test_skip_forward_ok_3x(self):
        with patch.object(actions, "do_youtube_control", return_value=True) as yt, \
                patch.object(actions, "do_say"):
            ok, msg = _run("podcast-control", {"action": "forward30"})
            self.assertTrue(ok)
            self.assertEqual(yt.call_count, 3)
            yt.assert_called_with("forward")
            self.assertIn("30", msg)

    def test_skip_back_ok_3x(self):
        with patch.object(actions, "do_youtube_control", return_value=True) as yt, \
                patch.object(actions, "do_say"):
            ok, _ = _run("podcast-control", {"action": "back30"})
            self.assertTrue(ok)
            self.assertEqual(yt.call_count, 3)
            yt.assert_called_with("rewind")

    def test_skip_fail_when_helper_false(self):
        with patch.object(actions, "do_youtube_control", return_value=False):
            self.assertFalse(_run("podcast-control", {"action": "forward30"})[0])
        with patch.object(actions, "do_youtube_control",
                          side_effect=RuntimeError("no yt")):
            self.assertFalse(_run("podcast-control", {"action": "back30"})[0])

    def test_speed_ok_and_fail(self):
        with patch.object(actions, "do_youtube_control", return_value=True), \
                patch.object(actions, "do_say"):
            self.assertTrue(_run("podcast-control", {"action": "speed_up"})[0])
            self.assertTrue(_run("podcast-control", {"action": "slow_down"})[0])
        with patch.object(actions, "do_youtube_control", return_value=False):
            self.assertFalse(_run("podcast-control", {"action": "speed_up"})[0])
            self.assertFalse(_run("podcast-control", {"action": "slow_down"})[0])

    def test_sleep_ok_registers_timer(self):
        with patch("powers.media.threading.Timer", FakeTimer), \
                patch.object(actions, "do_say"):
            FakeTimer.instances.clear()
            ok, msg = _run("podcast-control", {"action": "sleep", "minutes": 10})
            self.assertTrue(ok)
            self.assertIn("10", msg)
            self.assertEqual(len(FakeTimer.instances), 1)
            self.assertTrue(FakeTimer.instances[0].started)
            self.assertEqual(len(mpowers.list_sleep_timers()), 1)
            # Announce-then-pause callback fires correctly (fully mocked).
            with patch.object(actions, "do_say") as say, \
                    patch.object(actions, "do_system") as sys:
                FakeTimer.instances[0].fn(*FakeTimer.instances[0].args)
                say.assert_called_once()
                sys.assert_called_once_with("play_pause")

    def test_sleep_missing_minutes_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("podcast-control", {"action": "sleep"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("minute", msg.lower())

    def test_sleep_bad_range_fails(self):
        with patch.object(actions, "ask_user"):
            self.assertFalse(_run("podcast-control",
                                  {"action": "sleep", "minutes": 0})[0])
            self.assertFalse(_run("podcast-control",
                                  {"action": "sleep", "minutes": 999})[0])

    def test_missing_action_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, _ = _run("podcast-control", {})
            self.assertFalse(ok)
            ask.assert_called_once()


class NowPlayingTests(unittest.TestCase):
    def setUp(self):
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def tearDown(self):
        try:
            actions.SESSION.clear()
        except Exception:
            pass

    def test_ok_from_window_title(self):
        with patch.object(actions, "get_active_window_title",
                          return_value="Kesariya - Spotify"), \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("now-playing", {})
            self.assertTrue(ok)
            self.assertIn("Kesariya", msg)
            say.assert_called_once()

    def test_ok_from_session_fallback(self):
        try:
            actions.SESSION.update(media="Tum Hi Ho")
        except Exception:
            pass
        with patch.object(actions, "get_active_window_title", return_value=""), \
                patch.object(actions, "do_say"):
            ok, msg = _run("now-playing", {})
            self.assertTrue(ok)
            self.assertIn("Tum Hi Ho", msg)

    def test_fail_when_nothing(self):
        with patch.object(actions, "get_active_window_title", return_value=""):
            self.assertFalse(_run("now-playing", {})[0])

    def test_verify(self):
        verify = _by_id("now-playing").get("verify")
        self.assertTrue(callable(verify))
        with patch.object(actions, "get_active_window_title",
                          return_value="Kesariya - Spotify"):
            self.assertTrue(verify({}))
        with patch.object(actions, "get_active_window_title", return_value=""):
            try:
                actions.SESSION.clear()
            except Exception:
                pass
            self.assertFalse(verify({}))


class SlotTests(unittest.TestCase):
    def test_play_song_slots(self):
        slots = _by_id("play-song-by-name")["slots"]
        self.assertTrue(slots["song"]["required"])
        self.assertTrue(slots["song"]["question"])
        self.assertFalse(slots["service"]["required"])

    def test_lyrics_slot_optional(self):
        slots = _by_id("lyrics-lookup")["slots"]
        self.assertFalse(slots["song"]["required"])

    def test_queue_slots_optional(self):
        slots = _by_id("queue-add")["slots"]
        self.assertFalse(slots["song"]["required"])
        self.assertFalse(slots["action"]["required"])

    def test_podcast_slots_optional(self):
        slots = _by_id("podcast-control")["slots"]
        self.assertFalse(slots["action"]["required"])
        self.assertFalse(slots["minutes"]["required"])

    def test_now_playing_no_slots(self):
        self.assertEqual(_by_id("now-playing")["slots"], {})


if __name__ == "__main__":
    unittest.main()

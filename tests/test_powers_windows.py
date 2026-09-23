import re
import unittest
from unittest.mock import MagicMock, patch

import actions
import verification
from powers import windows as wpowers


def _by_id(pid):
    for p in wpowers.get_powers():
        if p["id"] == pid:
            return p
    raise AssertionError(f"power {pid!r} missing")


def _run(pid, params=None):
    return _by_id(pid)["run"](params or {})


class PowerTableTests(unittest.TestCase):
    def test_shape_and_unique_ids(self):
        powers = wpowers.get_powers()
        self.assertGreaterEqual(len(powers), 10)
        ids = [p["id"] for p in powers]
        self.assertEqual(len(ids), len(set(ids)))
        for p in powers:
            self.assertIn("id", p)
            self.assertIn("phrases", p)
            self.assertIn("slots", p)
            self.assertIn("run", p)
            self.assertTrue(callable(p["run"]))
            self.assertIn("en", p["phrases"])
            self.assertIn("hi_roman", p["phrases"])
            self.assertIn("hi_deva", p["phrases"])
            for lang, pats in p["phrases"].items():
                self.assertTrue(pats, f"{p['id']}/{lang} empty")
                for pat in pats:
                    re.compile(pat)  # must be valid regex
            for name, spec in p["slots"].items():
                self.assertIn("question", spec)
                self.assertIn("required", spec)
            if "verify" in p:
                self.assertTrue(callable(p["verify"]))

    def test_required_coverage(self):
        ids = {p["id"] for p in wpowers.get_powers()}
        # snap halves / quadrants / triple-split
        self.assertTrue(any("snap" in i and "half" in i for i in ids))
        self.assertTrue(any("quadrant" in i for i in ids))
        self.assertTrue(any("triple" in i for i in ids))
        # virtual desktop left/right/new
        self.assertTrue(any("desktop" in i for i in ids))
        # always-on-top
        self.assertTrue(any("top" in i for i in ids))
        # minimize-all-but-this
        self.assertTrue(any("minimize" in i for i in ids))
        # close all windows of one app
        self.assertTrue(any("close" in i for i in ids))
        # scroll + zoom + per-app volume
        self.assertTrue(any("scroll" in i for i in ids))
        self.assertTrue(any("zoom" in i for i in ids))
        self.assertTrue(any("volume" in i for i in ids))

    def test_reuses_actions_helpers_by_import(self):
        import pathlib
        src = pathlib.Path(wpowers.__file__).read_text(encoding="utf-8")
        self.assertIn("import actions", src)
        for helper in ("activate_app_window", "do_close_window", "do_minimize",
                       "do_maximize", "do_switch", "do_move_cursor", "do_system",
                       "do_scroll", "do_press"):
            self.assertIn(f"actions.{helper}", src,
                          f"windows.py must reuse actions.{helper}")
        # never copy helpers: no local re-definitions
        for name in ("def do_close_window", "def do_minimize", "def do_maximize",
                     "def activate_app_window", "def do_switch",
                     "def do_move_cursor", "def do_system", "def do_scroll"):
            self.assertNotIn(name, src)
        self.assertIn("verification.get_foreground_hwnd", src)

    def test_match_unknown_and_empty(self):
        self.assertIsNone(wpowers.match_power(""))
        self.assertIsNone(wpowers.match_power("   "))
        self.assertIsNone(wpowers.match_power("scramble eggs for breakfast"))
        self.assertIsNone(wpowers.match_power_id("scramble eggs"))


class PhraseMatchingTests(unittest.TestCase):
    def test_english(self):
        cases = {
            "snap this window to the left": "window_snap_half",
            "dock the window to the right half": "window_snap_half",
            "snap to the top-left quadrant": "window_snap_quadrant",
            "snap this window to the bottom-right corner": "window_snap_quadrant",
            "triple split this window to the left third": "window_snap_triple",
            "put this in the center third, three-way split": "window_snap_triple",
            "switch to the virtual desktop on the right": "window_virtual_desktop",
            "open a new virtual desktop": "window_virtual_desktop",
            "keep this window always on top": "window_always_on_top",
            "pin this window on top": "window_always_on_top",
            "minimize all other windows": "window_minimize_others",
            "minimize all but this window": "window_minimize_others",
            "close all chrome windows": "window_close_app_all",
            "close every notepad window": "window_close_app_all",
            "scroll down in chrome": "window_scroll",
            "scroll up": "window_scroll",
            "zoom in here": "window_zoom",
            "zoom out": "window_zoom",
            "set chrome volume to 50 percent": "window_app_volume",
            "chrome volume 50": "window_app_volume",
            "close this window": "window_basic",
            "minimize this window": "window_basic",
            "maximize this window": "window_basic",
            "switch window": "window_basic",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(wpowers.match_power_id(utter), pid)

    def test_hinglish_roman(self):
        cases = {
            "window ko left me snap karo": "window_snap_half",
            "window ko right half me dock karo": "window_snap_half",
            "window ko top-left kone me snap karo": "window_snap_quadrant",
            "bottom-right corner me snap karo": "window_snap_quadrant",
            "triple split karo left third me": "window_snap_triple",
            "teen hisso me baanto center third": "window_snap_triple",
            "virtual desktop right par jao": "window_virtual_desktop",
            "naya desktop kholo": "window_virtual_desktop",
            "window ko hamesha upar rakho": "window_always_on_top",
            "window pin karo top par": "window_always_on_top",
            "baaki sab windows minimize karo": "window_minimize_others",
            "sirf ye window rakho baaki minimize karo": "window_minimize_others",
            "chrome ke saare windows band karo": "window_close_app_all",
            "saare notepad windows band karo": "window_close_app_all",
            "neeche scroll karo": "window_scroll",
            "upar scroll karo chrome me": "window_scroll",
            "zoom in karo": "window_zoom",
            "zoom out karo": "window_zoom",
            "chrome ka volume 50 karo": "window_app_volume",
            "app ka volume 75 set karo": "window_app_volume",
            "window band karo": "window_basic",
            "window minimize karo": "window_basic",
            "window maximize karo": "window_basic",
            "window switch karo": "window_basic",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(wpowers.match_power_id(utter), pid)

    def test_hindi_devanagari(self):
        cases = {
            "विंडो को बाएँ स्नैप करो": "window_snap_half",
            "विंडो को दाएँ आधे में लगाओ": "window_snap_half",
            "विंडो को ऊपर-बाएँ कोने में स्नैप करो": "window_snap_quadrant",
            "नीचे-दाएँ कोने में स्नैप करो": "window_snap_quadrant",
            "ट्रिपल स्प्लिट करो बाएँ तिहाई में": "window_snap_triple",
            "तीन हिस्सों में बांटो बीच वाला": "window_snap_triple",
            "वर्चुअल डेस्कटॉप दाएँ पर जाओ": "window_virtual_desktop",
            "नया डेस्कटॉप खोलो": "window_virtual_desktop",
            "विंडो को हमेशा ऊपर रखो": "window_always_on_top",
            "विंडो पिन करो ऊपर": "window_always_on_top",
            "बाकी सब विंडो मिनिमाइज़ करो": "window_minimize_others",
            "सिर्फ यह विंडो रखो": "window_minimize_others",
            "क्रोम के सारे विंडो बंद करो": "window_close_app_all",
            "सभी नोटपैड विंडो बंद करो": "window_close_app_all",
            "नीचे स्क्रॉल करो": "window_scroll",
            "ऊपर स्क्रॉल करो": "window_scroll",
            "ज़ूम इन करो": "window_zoom",
            "ज़ूम आउट करो": "window_zoom",
            "क्रोम का वॉल्यूम 50 करो": "window_app_volume",
            "ऐप की आवाज़ 75 सेट करो": "window_app_volume",
            "विंडो बंद करो": "window_basic",
            "विंडो छोटा करो": "window_basic",
            "विंडो बड़ा करो": "window_basic",
            "विंडो बदलो": "window_basic",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(wpowers.match_power_id(utter), pid)


class RunOkFailTests(unittest.TestCase):
    def test_snap_half_ok_left(self):
        with patch.object(actions, "do_system") as snap, \
                patch.object(actions, "do_move_cursor"):
            ok, msg = _run("window_snap_half", {"side": "left"})
            self.assertTrue(ok)
            snap.assert_called_once_with("snap_left")
            self.assertIn("left", msg.lower())

    def test_snap_half_ok_right(self):
        with patch.object(actions, "do_system") as snap, \
                patch.object(actions, "do_move_cursor"):
            ok, _ = _run("window_snap_half", {"side": "right"})
            self.assertTrue(ok)
            snap.assert_called_once_with("snap_right")

    def test_snap_half_missing_slot(self):
        ok, msg = _run("window_snap_half", {})
        self.assertFalse(ok)
        self.assertIn("side", msg.lower())

    def test_snap_half_fail_system_raises(self):
        with patch.object(actions, "do_system", side_effect=RuntimeError("k")), \
                patch.object(actions, "do_move_cursor"):
            self.assertFalse(_run("window_snap_half", {"side": "left"})[0])

    def test_snap_quadrant_ok(self):
        with patch.object(actions, "do_system") as snap, \
                patch.object(actions, "do_press") as pr, \
                patch.object(actions, "do_move_cursor"):
            ok, msg = _run("window_snap_quadrant", {"corner": "top-left"})
            self.assertTrue(ok)
            snap.assert_called_once_with("snap_left")
            pr.assert_called_once_with("win+up")
            self.assertIn("top-left", msg.lower())

    def test_snap_quadrant_missing_and_fail(self):
        ok, msg = _run("window_snap_quadrant", {})
        self.assertFalse(ok)
        self.assertIn("corner", msg.lower())
        with patch.object(actions, "do_system", side_effect=RuntimeError("k")), \
                patch.object(actions, "do_press"), \
                patch.object(actions, "do_move_cursor"):
            self.assertFalse(_run("window_snap_quadrant", {"corner": "bottom-right"})[0])

    def test_snap_triple_ok_and_fail(self):
        with patch.object(actions, "do_system") as snap, \
                patch.object(actions, "do_press"), \
                patch.object(actions, "do_move_cursor"):
            ok, msg = _run("window_snap_triple", {"position": "left"})
            self.assertTrue(ok)
            snap.assert_called()
            self.assertIn("left", msg.lower())
        with patch.object(actions, "do_system") as snap, \
                patch.object(actions, "do_press") as pr, \
                patch.object(actions, "do_move_cursor"):
            ok, _ = _run("window_snap_triple", {"position": "center"})
            self.assertTrue(ok)
            snap.assert_called()
            pr.assert_called()
        ok, msg = _run("window_snap_triple", {})
        self.assertFalse(ok)
        self.assertIn("third", msg.lower())
        with patch.object(actions, "do_system", side_effect=RuntimeError("k")), \
                patch.object(actions, "do_press"), \
                patch.object(actions, "do_move_cursor"):
            self.assertFalse(_run("window_snap_triple", {"position": "right"})[0])

    def test_virtual_desktop_ok_and_fail(self):
        with patch.object(actions, "do_press") as pr:
            ok, _ = _run("window_virtual_desktop", {"action": "left"})
            self.assertTrue(ok)
            pr.assert_called_once_with("win+ctrl+left")
        with patch.object(actions, "do_press") as pr:
            ok, _ = _run("window_virtual_desktop", {"action": "new"})
            self.assertTrue(ok)
            pr.assert_called_once_with("win+ctrl+d")
        with patch.object(actions, "do_press") as pr:
            ok, _ = _run("window_virtual_desktop", {"action": "right"})
            self.assertTrue(ok)
            pr.assert_called_once_with("win+ctrl+right")
        ok, msg = _run("window_virtual_desktop", {})
        self.assertFalse(ok)
        self.assertIn("desktop", msg.lower())
        with patch.object(actions, "do_press", side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_virtual_desktop", {"action": "left"})[0])

    def test_always_on_top_ok_via_win32(self):
        with patch.object(verification, "get_foreground_hwnd", return_value=1234), \
                patch("win32gui.SetWindowPos") as swp:
            ok, msg = _run("window_always_on_top", {"mode": "on"})
            self.assertTrue(ok)
            swp.assert_called_once()
            self.assertIn("top", msg.lower())

    def test_always_on_top_no_window_fails(self):
        with patch.object(verification, "get_foreground_hwnd", return_value=0):
            ok, _ = _run("window_always_on_top", {})
            self.assertFalse(ok)

    def test_always_on_top_fail_win32_raises(self):
        with patch.object(verification, "get_foreground_hwnd", return_value=1234), \
                patch("win32gui.SetWindowPos", side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_always_on_top", {"mode": "toggle"})[0])

    def test_minimize_others_ok_and_fail(self):
        with patch.object(actions, "do_press") as pr:
            ok, msg = _run("window_minimize_others", {})
            self.assertTrue(ok)
            pr.assert_called_once_with("win+home")
            self.assertIn("minimiz", msg.lower())
        with patch.object(actions, "do_press", side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_minimize_others", {})[0])

    def test_close_all_ok(self):
        w1, w2 = MagicMock(), MagicMock()
        with patch.object(actions, "find_matching_windows", return_value=[w1, w2]), \
                patch.object(actions, "_focus_window_now", return_value=True,
                             create=True), \
                patch.object(actions, "do_close_window") as close:
            ok, msg = _run("window_close_app_all", {"app": "chrome"})
            self.assertTrue(ok)
            self.assertEqual(close.call_count, 2)
            self.assertIn("chrome", msg.lower())

    def test_close_all_missing_and_not_found(self):
        ok, msg = _run("window_close_app_all", {})
        self.assertFalse(ok)
        self.assertIn("which app", msg.lower())
        with patch.object(actions, "find_matching_windows", return_value=[]):
            ok, _ = _run("window_close_app_all", {"app": "chrome"})
            self.assertFalse(ok)

    def test_close_all_fail_close_raises(self):
        w1 = MagicMock()
        with patch.object(actions, "find_matching_windows", return_value=[w1]), \
                patch.object(actions, "_focus_window_now", return_value=True,
                             create=True), \
                patch.object(actions, "do_close_window",
                             side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_close_app_all", {"app": "chrome"})[0])

    def test_scroll_ok_with_app(self):
        with patch.object(actions, "activate_app_window", return_value=True) as foc, \
                patch.object(actions, "do_scroll") as sc:
            ok, msg = _run("window_scroll", {"direction": "down", "app": "chrome"})
            self.assertTrue(ok)
            foc.assert_called_once_with("chrome")
            sc.assert_called_once()
            self.assertIn("down", msg.lower())

    def test_scroll_ok_no_app(self):
        with patch.object(actions, "do_scroll") as sc:
            ok, _ = _run("window_scroll", {"direction": "up"})
            self.assertTrue(ok)
            sc.assert_called_once()

    def test_scroll_missing_and_focus_fail(self):
        ok, msg = _run("window_scroll", {})
        self.assertFalse(ok)
        self.assertIn("direction", msg.lower())
        with patch.object(actions, "activate_app_window", return_value=False):
            self.assertFalse(_run("window_scroll",
                                  {"direction": "down", "app": "chrome"})[0])
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch.object(actions, "do_scroll", side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_scroll", {"direction": "down"})[0])

    def test_zoom_ok_and_fail(self):
        with patch.object(actions, "do_press") as pr:
            ok, _ = _run("window_zoom", {"direction": "in"})
            self.assertTrue(ok)
            pr.assert_called_once_with("ctrl+plus")
        with patch.object(actions, "do_press") as pr:
            ok, _ = _run("window_zoom", {"direction": "out"})
            self.assertTrue(ok)
            pr.assert_called_once_with("ctrl+minus")
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch.object(actions, "do_press") as pr:
            ok, _ = _run("window_zoom", {"direction": "in", "app": "chrome"})
            self.assertTrue(ok)
            pr.assert_called()
        ok, msg = _run("window_zoom", {})
        self.assertFalse(ok)
        self.assertIn("zoom", msg.lower())
        with patch.object(actions, "do_press", side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_zoom", {"direction": "in"})[0])
        with patch.object(actions, "activate_app_window", return_value=False):
            self.assertFalse(_run("window_zoom",
                                  {"direction": "in", "app": "nope"})[0])

    def test_app_volume_ok(self):
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch("subprocess.run") as run:
            ok, msg = _run("window_app_volume", {"app": "chrome", "level": "50"})
            self.assertTrue(ok)
            run.assert_called_once()
            self.assertIn("50", msg)

    def test_app_volume_missing_and_bad_level(self):
        ok, msg = _run("window_app_volume", {"app": "chrome"})
        self.assertFalse(ok)
        self.assertIn("0", msg)
        ok, _ = _run("window_app_volume", {"level": "50"})
        self.assertFalse(ok)
        ok, _ = _run("window_app_volume", {"app": "chrome", "level": "loud"})
        self.assertFalse(ok)
        ok, _ = _run("window_app_volume", {"app": "chrome", "level": "150"})
        self.assertFalse(ok)

    def test_app_volume_focus_fail_and_subprocess_fail(self):
        with patch.object(actions, "activate_app_window", return_value=False):
            self.assertFalse(_run("window_app_volume",
                                  {"app": "chrome", "level": "50"})[0])
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch("subprocess.run", side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_app_volume",
                                  {"app": "chrome", "level": "50"})[0])

    def test_window_basic_close_minimize_maximize_switch(self):
        with patch.object(actions, "do_close_window") as close:
            ok, _ = _run("window_basic", {"op": "close"})
            self.assertTrue(ok)
            close.assert_called_once_with()
        with patch.object(actions, "do_minimize") as mini:
            ok, _ = _run("window_basic", {"op": "minimize"})
            self.assertTrue(ok)
            mini.assert_called_once_with()
        with patch.object(actions, "do_maximize") as maxi:
            ok, _ = _run("window_basic", {"op": "maximize"})
            self.assertTrue(ok)
            maxi.assert_called_once_with()
        with patch.object(actions, "do_switch") as sw:
            ok, _ = _run("window_basic", {"op": "switch"})
            self.assertTrue(ok)
            sw.assert_called_once_with()

    def test_window_basic_with_app_and_fail(self):
        with patch.object(actions, "activate_app_window", return_value=True), \
                patch.object(actions, "do_close_window"):
            self.assertTrue(_run("window_basic",
                                 {"op": "close", "app": "chrome"})[0])
        with patch.object(actions, "activate_app_window", return_value=False):
            self.assertFalse(_run("window_basic",
                                  {"op": "close", "app": "nope"})[0])
        ok, msg = _run("window_basic", {})
        self.assertFalse(ok)
        self.assertIn("close", msg.lower())
        with patch.object(actions, "do_close_window",
                           side_effect=RuntimeError("k")):
            self.assertFalse(_run("window_basic", {"op": "close"})[0])


class SlotTests(unittest.TestCase):
    def test_required_slots(self):
        for pid, slot in (("window_snap_half", "side"),
                          ("window_snap_quadrant", "corner"),
                          ("window_snap_triple", "position"),
                          ("window_virtual_desktop", "action"),
                          ("window_close_app_all", "app"),
                          ("window_scroll", "direction"),
                          ("window_zoom", "direction"),
                          ("window_basic", "op")):
            with self.subTest(pid=pid):
                spec = _by_id(pid)["slots"][slot]
                self.assertTrue(spec["required"])
                self.assertTrue(spec["question"])

    def test_app_volume_slots_required(self):
        slots = _by_id("window_app_volume")["slots"]
        self.assertTrue(slots["app"]["required"])
        self.assertTrue(slots["level"]["required"])
        self.assertTrue(slots["app"]["question"])
        self.assertTrue(slots["level"]["question"])
        ok, msg = _run("window_app_volume", {})
        self.assertFalse(ok)
        self.assertTrue(msg)

    def test_optional_slots(self):
        self.assertFalse(_by_id("window_always_on_top")["slots"]["mode"]["required"])
        self.assertFalse(_by_id("window_scroll")["slots"]["app"]["required"])
        self.assertFalse(_by_id("window_zoom")["slots"]["app"]["required"])
        self.assertFalse(_by_id("window_basic")["slots"]["app"]["required"])

    def test_minimize_others_no_required_slots(self):
        self.assertEqual(_by_id("window_minimize_others")["slots"], {})


class VerifyTests(unittest.TestCase):
    def test_foreground_verify_uses_hwnd(self):
        for pid in ("window_snap_half", "window_snap_quadrant",
                    "window_snap_triple", "window_virtual_desktop",
                    "window_always_on_top", "window_minimize_others",
                    "window_scroll", "window_zoom", "window_basic"):
            with self.subTest(pid=pid):
                verify = _by_id(pid).get("verify")
                self.assertTrue(callable(verify))
                with patch.object(verification, "get_foreground_hwnd",
                                  return_value=999):
                    self.assertTrue(verify({}))
                with patch.object(verification, "get_foreground_hwnd",
                                  return_value=0):
                    self.assertFalse(verify({}))

    def test_close_all_verify_uses_window_list(self):
        verify = _by_id("window_close_app_all").get("verify")
        self.assertTrue(callable(verify))
        with patch.object(actions, "find_matching_windows", return_value=[]):
            self.assertTrue(verify({"app": "chrome"}))
        w = MagicMock()
        with patch.object(actions, "find_matching_windows", return_value=[w]):
            self.assertFalse(verify({"app": "chrome"}))

    def test_app_volume_verify_uses_foreground(self):
        verify = _by_id("window_app_volume").get("verify")
        self.assertTrue(callable(verify))
        with patch.object(verification, "get_active_window_title",
                          return_value="Chrome - YouTube"), \
                patch.object(verification, "get_foreground_hwnd",
                             return_value=111):
            self.assertTrue(verify({"app": "chrome"}))
        with patch.object(verification, "get_active_window_title",
                          return_value="Notepad"), \
                patch.object(verification, "get_foreground_hwnd",
                             return_value=0):
            self.assertFalse(verify({"app": "chrome"}))


if __name__ == "__main__":
    unittest.main()

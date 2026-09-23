import re
import unittest
from unittest.mock import patch

import actions
import verification
from powers import browser as bpowers


def _by_id(pid):
    for p in bpowers.get_powers():
        if p["id"] == pid:
            return p
    raise AssertionError(f"power {pid!r} missing")


def _run(pid, params=None):
    return _by_id(pid)["run"](params or {})


class PowerTableTests(unittest.TestCase):
    def test_shape_and_unique_ids(self):
        powers = bpowers.get_powers()
        self.assertGreaterEqual(len(powers), 14)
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

    def test_no_duplicate_of_covered_core_intents(self):
        # tabs open/close, basic search, back/forward belong to
        # actions/operators and must NOT be claimed here.
        ids = {p["id"] for p in bpowers.get_powers()}
        for forbidden in ("browser_new_tab", "browser_close_tab",
                          "browser_search", "browser_back", "browser_forward",
                          "browser_reopen_tab", "browser_next_tab",
                          "browser_prev_tab", "browser_refresh"):
            self.assertNotIn(forbidden, ids)
        for utter in ("open a new tab", "close this tab",
                      "search for cute cats", "go back", "go forward"):
            self.assertIsNone(bpowers.match_power(utter),
                              f"gap power wrongly claims {utter!r}")

    def test_match_unknown_and_empty(self):
        self.assertIsNone(bpowers.match_power(""))
        self.assertIsNone(bpowers.match_power("   "))
        self.assertIsNone(bpowers.match_power("scramble eggs for breakfast"))
        self.assertIsNone(bpowers.match_power_id("scramble eggs"))


class PhraseMatchingTests(unittest.TestCase):
    def test_english(self):
        cases = {
            "please pin this tab": "browser_pin_tab",
            "mute this tab": "browser_mute_tab",
            "duplicate this tab": "browser_duplicate_tab",
            "open bookmark GitHub": "browser_open_bookmark",
            "turn on reading mode": "browser_reading_mode",
            "take a full-page screenshot": "browser_full_screenshot",
            "download file from this link": "browser_download_link",
            "save this page as pdf": "browser_save_pdf",
            "print this page": "browser_print",
            "save my profile": "browser_save_profile",
            "fill this form": "browser_fill_form",
            "what's the price of this product": "browser_price_check",
            "summarize this page": "browser_summarize_page",
            "read this page aloud": "browser_read_aloud",
            "translate this page": "browser_translate",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(bpowers.match_power_id(utter), pid)

    def test_hinglish_roman(self):
        cases = {
            "tab pin karo": "browser_pin_tab",
            "tab ko mute karo": "browser_mute_tab",
            "tab ko duplicate karo": "browser_duplicate_tab",
            "bookmark kholo GitHub": "browser_open_bookmark",
            "reading mode on karo": "browser_reading_mode",
            "poore page ka screenshot lo": "browser_full_screenshot",
            "link se file download karo": "browser_download_link",
            "page ko pdf mein save karo": "browser_save_pdf",
            "page print karo": "browser_print",
            "meri details yaad rakho": "browser_save_profile",
            "form bharo": "browser_fill_form",
            "keemat batao": "browser_price_check",
            "is page ka summary do": "browser_summarize_page",
            "page ko padh kar sunao": "browser_read_aloud",
            "page ko translate karo": "browser_translate",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(bpowers.match_power_id(utter), pid)

    def test_hindi_devanagari(self):
        cases = {
            "इस टैब को पिन कर": "browser_pin_tab",
            "टैब को म्यूट कर": "browser_mute_tab",
            "टैब को डुप्लीकेट कर": "browser_duplicate_tab",
            "बुकमार्क खोल GitHub": "browser_open_bookmark",
            "रीडिंग मोड चालू करो": "browser_reading_mode",
            "पूरे पेज का स्क्रीनशॉट लो": "browser_full_screenshot",
            "लिंक से फाइल डाउनलोड कर": "browser_download_link",
            "पेज को पीडीएफ में सेव कर": "browser_save_pdf",
            "पेज प्रिंट कर": "browser_print",
            "मेरी जानकारी याद रख": "browser_save_profile",
            "फॉर्म भरो": "browser_fill_form",
            "कीमत बताओ": "browser_price_check",
            "इस पेज का सारांश दो": "browser_summarize_page",
            "पेज को पढ़कर सुनाओ": "browser_read_aloud",
            "पेज का अनुवाद कर": "browser_translate",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(bpowers.match_power_id(utter), pid)


class RunOkFailTests(unittest.TestCase):
    def test_pin_ok_via_ocr(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True) as ocr:
            ok, msg = _run("browser_pin_tab")
            self.assertTrue(ok)
            self.assertIn("pin", msg.lower())
            ocr.assert_called()

    def test_pin_fallback_hotkey_ok(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=False), \
                patch.object(actions, "do_press") as pr:
            ok, _ = _run("browser_pin_tab")
            self.assertTrue(ok)
            pr.assert_called_once_with("ctrl+shift+p")

    def test_pin_fail_no_focus(self):
        with patch.object(actions, "ensure_browser_focus", return_value=False), \
                patch.object(actions, "do_press") as pr:
            ok, _ = _run("browser_pin_tab")
            self.assertFalse(ok)
            pr.assert_not_called()

    def test_pin_fail_press_raises(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=False), \
                patch.object(actions, "do_press", side_effect=RuntimeError("k")):
            self.assertFalse(_run("browser_pin_tab")[0])

    def test_mute_ok_and_fail(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True):
            self.assertTrue(_run("browser_mute_tab")[0])
        with patch.object(actions, "ensure_browser_focus", return_value=False):
            self.assertFalse(_run("browser_mute_tab")[0])
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=False), \
                patch.object(actions, "do_press", side_effect=RuntimeError("k")):
            self.assertFalse(_run("browser_mute_tab")[0])

    def test_duplicate_ok(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_browser_address", return_value=True) as addr, \
                patch.object(actions, "do_press") as pr:
            ok, msg = _run("browser_duplicate_tab")
            self.assertTrue(ok)
            addr.assert_called_once_with()
            pr.assert_called_once_with("alt+enter")
            self.assertIn("duplicat", msg.lower())

    def test_duplicate_fail_address(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_browser_address", return_value=False), \
                patch.object(actions, "do_press") as pr:
            self.assertFalse(_run("browser_duplicate_tab")[0])
            pr.assert_not_called()

    def test_duplicate_fail_no_focus(self):
        with patch.object(actions, "ensure_browser_focus", return_value=False):
            self.assertFalse(_run("browser_duplicate_tab")[0])

    def test_bookmark_ok(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_press"), \
                patch.object(actions, "do_ocr_click", return_value=True) as ocr:
            ok, msg = _run("browser_open_bookmark", {"bookmark": "GitHub"})
            self.assertTrue(ok)
            ocr.assert_called_once_with("GitHub")
            self.assertIn("GitHub", msg)

    def test_bookmark_missing_slot_asks(self):
        ok, msg = _run("browser_open_bookmark", {})
        self.assertFalse(ok)
        self.assertIn("bookmark", msg.lower())

    def test_bookmark_not_found_fails(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_press"), \
                patch.object(actions, "do_ocr_click", return_value=False):
            ok, _ = _run("browser_open_bookmark", {"bookmark": "Nope"})
            self.assertFalse(ok)

    def test_reading_mode_ok_and_fail(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True):
            self.assertTrue(_run("browser_reading_mode")[0])
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=False), \
                patch.object(actions, "do_press") as pr:
            self.assertTrue(_run("browser_reading_mode")[0])
            pr.assert_called_once_with("ctrl+shift+r")
        with patch.object(actions, "ensure_browser_focus", return_value=False):
            self.assertFalse(_run("browser_reading_mode")[0])

    def test_full_screenshot_ok_and_fail(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_screenshot") as shot:
            ok, _ = _run("browser_full_screenshot")
            self.assertTrue(ok)
            shot.assert_called_once_with()
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_screenshot", side_effect=RuntimeError("c")):
            self.assertFalse(_run("browser_full_screenshot")[0])
        with patch.object(actions, "ensure_browser_focus", return_value=False):
            self.assertFalse(_run("browser_full_screenshot")[0])

    def test_download_url_ok(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_browser_go") as go:
            ok, _ = _run("browser_download_link",
                         {"link": "https://example.com/f.pdf"})
            self.assertTrue(ok)
            go.assert_called_once_with("https://example.com/f.pdf")

    def test_download_ocr_ok_and_missing_asks(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True):
            self.assertTrue(_run("browser_download_link", {"link": "Invoice"})[0])
        ok, msg = _run("browser_download_link", {})
        self.assertFalse(ok)
        self.assertIn("link", msg.lower())

    def test_download_not_found_fails(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=False):
            self.assertFalse(_run("browser_download_link", {"link": "Nope"})[0])

    def test_save_pdf_ok_and_fail(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_press") as pr, \
                patch.object(actions, "do_say"):
            ok, msg = _run("browser_save_pdf")
            self.assertTrue(ok)
            pr.assert_called_once_with("ctrl+p")
            self.assertIn("pdf", msg.lower())
        with patch.object(actions, "ensure_browser_focus", return_value=False), \
                patch.object(actions, "do_press") as pr:
            self.assertFalse(_run("browser_save_pdf")[0])
            pr.assert_not_called()
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_press", side_effect=RuntimeError("k")):
            self.assertFalse(_run("browser_save_pdf")[0])

    def test_print_ok_and_fail(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_press") as pr:
            ok, msg = _run("browser_print")
            self.assertTrue(ok)
            pr.assert_called_once_with("ctrl+p")
            self.assertIn("print", msg.lower())
        with patch.object(actions, "ensure_browser_focus", return_value=False):
            self.assertFalse(_run("browser_print")[0])

    def test_save_profile_asks_when_empty(self):
        ok, msg = _run("browser_save_profile", {})
        self.assertFalse(ok)
        self.assertIn("remember", msg.lower())

    def test_save_profile_ok_and_fail(self):
        with patch.object(bpowers, "save_form_profile", return_value=True):
            self.assertTrue(_run("browser_save_profile", {"name": "Asha"})[0])
        with patch.object(bpowers, "save_form_profile", return_value=False):
            self.assertFalse(_run("browser_save_profile", {"name": "Asha"})[0])

    def test_fill_form_missing_profile_asks(self):
        with patch.object(bpowers, "load_form_profile", return_value={}):
            ok, msg = _run("browser_fill_form", {})
            self.assertFalse(ok)
            self.assertIn("name", msg.lower())

    def test_fill_form_ok_uses_stored_profile(self):
        stored = {"name": "Asha", "email": "a@x.com"}
        with patch.object(bpowers, "load_form_profile", return_value=dict(stored)), \
                patch.object(bpowers, "save_form_profile", return_value=True), \
                patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions, "do_type") as ty, \
                patch.object(actions, "do_press"):
            ok, msg = _run("browser_fill_form", {})
            self.assertTrue(ok)
            typed = [c.args[0] for c in ty.call_args_list]
            self.assertIn("Asha", typed)
            self.assertIn("a@x.com", typed)
            self.assertIn("name", msg.lower())

    def test_fill_form_type_crash_fails(self):
        with patch.object(bpowers, "load_form_profile", return_value={}), \
                patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions, "do_type", side_effect=RuntimeError("t")), \
                patch.object(actions, "do_press"):
            self.assertFalse(_run("browser_fill_form", {"name": "Asha"})[0])

    def test_price_check_ok(self):
        page = "SuperPhone X Price ₹12,999 In Stock. Add to cart now."
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value=page), \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("browser_price_check")
            self.assertTrue(ok)
            self.assertIn("12,999", msg)
            say.assert_called_once()

    def test_price_check_no_price_fails(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value="hello world"):
            self.assertFalse(_run("browser_price_check")[0])
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value=""):
            ok, _ = _run("browser_price_check")
            self.assertFalse(ok)

    def test_summarize_ok_and_empty_fail(self):
        page = "First sentence here. Second sentence here. Third one. Fourth extra."
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value=page), \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("browser_summarize_page")
            self.assertTrue(ok)
            self.assertIn("First sentence", msg)
            say.assert_called_once()
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value=""):
            self.assertFalse(_run("browser_summarize_page")[0])

    def test_read_aloud_ok_and_empty_fail(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value="Hello page"), \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("browser_read_aloud")
            self.assertTrue(ok)
            say.assert_called_once_with("Hello page")
            self.assertIn("read", msg.lower())
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value=""):
            self.assertFalse(_run("browser_read_aloud")[0])

    def test_translate_selection_ok(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_say"):
            ok, msg = _run("browser_translate",
                           {"target_lang": "hindi", "text": "hello world"})
            self.assertTrue(ok)
            url = go.call_args[0][0]
            self.assertIn("translate.google.com", url)
            self.assertIn("tl=hi", url)
            self.assertIn("hello", url)
            self.assertIn("hi", msg)

    def test_translate_page_text_ok(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value="Good morning"), \
                patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_say"):
            self.assertTrue(_run("browser_translate", {"target_lang": "en"})[0])
            self.assertIn("tl=en", go.call_args[0][0])

    def test_translate_no_text_fails(self):
        with patch.object(actions, "ensure_browser_focus", return_value=True), \
                patch.object(bpowers, "_get_page_text", return_value=""):
            ok, _ = _run("browser_translate", {})
            self.assertFalse(ok)


class SlotTests(unittest.TestCase):
    def test_required_bookmark_slot(self):
        spec = _by_id("browser_open_bookmark")["slots"]["bookmark"]
        self.assertTrue(spec["required"])
        self.assertTrue(spec["question"])
        ok, msg = _run("browser_open_bookmark", {})
        self.assertFalse(ok)
        self.assertTrue(msg)

    def test_download_slot_required(self):
        spec = _by_id("browser_download_link")["slots"]["link"]
        self.assertTrue(spec["required"])
        self.assertTrue(spec["question"])

    def test_form_slots_have_questions(self):
        slots = _by_id("browser_fill_form")["slots"]
        for field in ("name", "email", "phone", "address"):
            self.assertIn(field, slots)
            self.assertTrue(slots[field]["question"])

    def test_translate_slots_optional(self):
        slots = _by_id("browser_translate")["slots"]
        self.assertFalse(slots["target_lang"]["required"])
        self.assertFalse(slots["text"]["required"])


class VerifyTests(unittest.TestCase):
    def test_screenshot_verify_uses_file_check(self):
        verify = _by_id("browser_full_screenshot").get("verify")
        self.assertTrue(callable(verify))
        with patch.object(verification, "verify_file_written", return_value=True):
            self.assertTrue(verify({}))
        with patch.object(verification, "verify_file_written", return_value=False):
            self.assertFalse(verify({}))

    def test_print_verify_uses_dialog_check(self):
        for pid in ("browser_save_pdf", "browser_print"):
            verify = _by_id(pid).get("verify")
            self.assertTrue(callable(verify))
            with patch.object(verification, "verify_dialog_open", return_value=True):
                self.assertTrue(verify({}))
            with patch.object(verification, "verify_dialog_open", return_value=False):
                self.assertFalse(verify({}))


if __name__ == "__main__":
    unittest.main()

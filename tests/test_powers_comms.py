import re
import unittest
from unittest.mock import patch

import actions
import operators
import verification
from powers import comms as cpowers


def _by_id(pid):
    for p in cpowers.get_powers():
        if p["id"] == pid:
            return p
    raise AssertionError(f"power {pid!r} missing")


def _run(pid, params=None):
    return _by_id(pid)["run"](params or {})


FULL_EMAIL = {"to": "aman@example.com", "subject": "Hello", "body": "See you soon"}
FULL_EVENT = {"title": "Standup", "time": "tomorrow 10am"}
MEET_LINK = "https://meet.google.com/abc-defg-hij"


class PowerTableTests(unittest.TestCase):
    def test_shape_and_unique_ids(self):
        powers = cpowers.get_powers()
        self.assertGreaterEqual(len(powers), 7)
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
                self.assertTrue(spec["question"])
            if "verify" in p:
                self.assertTrue(callable(p["verify"]))

    def test_expected_ids_present(self):
        ids = {p["id"] for p in cpowers.get_powers()}
        for pid in ("comms_email_send", "comms_inbox_triage",
                    "comms_calendar_next", "comms_calendar_create",
                    "comms_message_read", "comms_otp_copy",
                    "comms_call_join"):
            self.assertIn(pid, ids)

    def test_no_duplicate_of_searchable_app_chat_open(self):
        # WhatsApp/Slack/Telegram/Discord chat-open basics belong to
        # searchable_app and must NOT be claimed here.
        for utter in ("open whatsapp chat with Aman",
                      "message Aman on whatsapp",
                      "open slack channel general",
                      "open telegram chat with Ravi",
                      "open discord channel lobby"):
            self.assertIsNone(cpowers.match_power(utter),
                              f"comms wrongly claims {utter!r}")

    def test_match_unknown_and_empty(self):
        self.assertIsNone(cpowers.match_power(""))
        self.assertIsNone(cpowers.match_power("   "))
        self.assertIsNone(cpowers.match_power("scramble eggs for breakfast"))
        self.assertIsNone(cpowers.match_power_id("scramble eggs"))


class PhraseMatchingTests(unittest.TestCase):
    def test_english(self):
        cases = {
            "send an email to Aman": "comms_email_send",
            "check my inbox": "comms_inbox_triage",
            "what's next on my calendar": "comms_calendar_next",
            "schedule a meeting tomorrow": "comms_calendar_create",
            "read my last message": "comms_message_read",
            "copy the verification code": "comms_otp_copy",
            "join my meeting": "comms_call_join",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(cpowers.match_power_id(utter), pid)

    def test_hinglish_roman(self):
        cases = {
            "email bhejo": "comms_email_send",
            "inbox dekho": "comms_inbox_triage",
            "agla meeting kya hai": "comms_calendar_next",
            "kal meeting rakho": "comms_calendar_create",
            "last message padho": "comms_message_read",
            "otp batao": "comms_otp_copy",
            "meeting join karo": "comms_call_join",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(cpowers.match_power_id(utter), pid)

    def test_hindi_devanagari(self):
        cases = {
            "ईमेल भेजो": "comms_email_send",
            "इनबॉक्स देखो": "comms_inbox_triage",
            "अगली मीटिंग क्या है": "comms_calendar_next",
            "कल मीटिंग रखो": "comms_calendar_create",
            "आखिरी मैसेज पढ़ो": "comms_message_read",
            "ओटीपी बताओ": "comms_otp_copy",
            "मीटिंग जॉइन करो": "comms_call_join",
        }
        for utter, pid in cases.items():
            with self.subTest(utter=utter):
                self.assertEqual(cpowers.match_power_id(utter), pid)


class EmailSendTests(unittest.TestCase):
    def test_ok(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 9, "total": 9,
                                        "failed_step": None}) as rg, \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("comms_email_send", dict(FULL_EMAIL))
            self.assertTrue(ok)
            self.assertIn("aman@example.com", msg)
            rg.assert_called_once()
            say.assert_called_once()

    def test_fail_goal(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": False, "done": 0, "total": 9,
                                        "failed_step": 0}), \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("comms_email_send", dict(FULL_EMAIL))
            self.assertFalse(ok)
            self.assertTrue(msg)
            say.assert_not_called()

    def test_crash_fails(self):
        with patch.object(operators, "run_goal",
                          side_effect=RuntimeError("nav dead")):
            self.assertFalse(_run("comms_email_send", dict(FULL_EMAIL))[0])

    def test_missing_to_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("comms_email_send", {})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("who", ask.call_args[0][0].lower())
            self.assertIn("who", msg.lower())

    def test_missing_subject_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("comms_email_send", {"to": "a@b.com"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("subject", ask.call_args[0][0].lower())
            self.assertIn("subject", msg.lower())

    def test_missing_body_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("comms_email_send",
                            {"to": "a@b.com", "subject": "Hi"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("say", ask.call_args[0][0].lower())
            self.assertTrue(msg)


class InboxTriageTests(unittest.TestCase):
    OCR = "Invoice due Monday\nTeam lunch Friday\nBuild passed"

    def test_ok(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 2, "total": 2,
                                        "failed_step": None}) as rg, \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("comms_inbox_triage", {"ocr_text": self.OCR})
            self.assertTrue(ok)
            self.assertIn("3", msg)
            self.assertIn("Invoice", msg)
            rg.assert_called_once()
            say.assert_called_once()

    def test_fail_open(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": False, "done": 0, "total": 2,
                                        "failed_step": 0}):
            ok, _ = _run("comms_inbox_triage", {"ocr_text": self.OCR})
            self.assertFalse(ok)

    def test_fail_unreadable(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 2, "total": 2,
                                        "failed_step": None}):
            ok, _ = _run("comms_inbox_triage", {"ocr_text": ""})
            self.assertFalse(ok)


class CalendarNextTests(unittest.TestCase):
    OCR = "Standup 10am\nLunch with Priya 1pm"

    def test_ok(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 2, "total": 2,
                                        "failed_step": None}), \
                patch.object(actions, "do_say") as say:
            ok, msg = _run("comms_calendar_next", {"ocr_text": self.OCR})
            self.assertTrue(ok)
            self.assertIn("Standup", msg)
            say.assert_called_once()

    def test_fail_open(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": False, "done": 0, "total": 2,
                                        "failed_step": 0}):
            self.assertFalse(
                _run("comms_calendar_next", {"ocr_text": self.OCR})[0])

    def test_fail_unreadable(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 2, "total": 2,
                                        "failed_step": None}):
            self.assertFalse(
                _run("comms_calendar_next", {"ocr_text": "   "})[0])


class CalendarCreateTests(unittest.TestCase):
    def test_ok(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 7, "total": 7,
                                        "failed_step": None}) as rg, \
                patch.object(actions, "do_say"):
            ok, msg = _run("comms_calendar_create", dict(FULL_EVENT))
            self.assertTrue(ok)
            self.assertIn("Standup", msg)
            rg.assert_called_once()

    def test_fail_goal(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": False, "done": 1, "total": 7,
                                        "failed_step": 1}):
            self.assertFalse(
                _run("comms_calendar_create", dict(FULL_EVENT))[0])

    def test_missing_title_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("comms_calendar_create", {})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("called", ask.call_args[0][0].lower())
            self.assertTrue(msg)

    def test_missing_time_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("comms_calendar_create", {"title": "Standup"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("when", ask.call_args[0][0].lower())
            self.assertIn("when", msg.lower())


class MessageReadTests(unittest.TestCase):
    def test_ok_reads_last_line(self):
        with patch.object(actions, "do_say") as say:
            ok, msg = _run("comms_message_read",
                            {"chat_text": "hi\nhello\nsee you at 5"})
            self.assertTrue(ok)
            self.assertEqual(msg, "see you at 5")
            say.assert_called_once_with("see you at 5")

    def test_fail_empty(self):
        with patch.object(actions, "do_say") as say:
            ok, _ = _run("comms_message_read", {"chat_text": "   "})
            self.assertFalse(ok)
            say.assert_not_called()

    def test_crash_fails(self):
        with patch.object(cpowers, "_get_screen_text",
                          side_effect=RuntimeError("ocr dead")):
            self.assertFalse(_run("comms_message_read", {})[0])


class OtpCopyTests(unittest.TestCase):
    def test_ok_copies_latest(self):
        text = "first code 1122 then newest 482913 ok"
        with patch.object(actions, "do_clipboard", return_value=True) as cb, \
                patch.object(actions, "do_say"):
            ok, msg = _run("comms_otp_copy", {"chat_text": text})
            self.assertTrue(ok)
            self.assertIn("482913", msg)
            cb.assert_called_once_with("copy", "482913")

    def test_fail_no_code(self):
        with patch.object(actions, "do_clipboard") as cb:
            ok, _ = _run("comms_otp_copy",
                          {"chat_text": "hello, no digits here"})
            self.assertFalse(ok)
            cb.assert_not_called()

    def test_fail_empty_screen(self):
        with patch.object(actions, "do_clipboard") as cb:
            self.assertFalse(_run("comms_otp_copy", {"chat_text": ""})[0])
            cb.assert_not_called()

    def test_code_regex_boundaries(self):
        self.assertIsNone(cpowers.CODE_RE.search("123"))
        self.assertIsNone(cpowers.CODE_RE.search("123456789"))
        self.assertIsNotNone(cpowers.CODE_RE.search("code 482913 ok"))


class CallJoinTests(unittest.TestCase):
    def test_ok_link(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": True, "done": 1, "total": 1,
                                        "failed_step": None}) as rg, \
                patch.object(actions, "do_say"):
            ok, msg = _run("comms_call_join", {"target": MEET_LINK})
            self.assertTrue(ok)
            self.assertIn(MEET_LINK, msg)
            rg.assert_called_once()

    def test_fail_goal(self):
        with patch.object(operators, "run_goal",
                          return_value={"ok": False, "done": 0, "total": 1,
                                        "failed_step": 0}):
            self.assertFalse(
                _run("comms_call_join", {"target": MEET_LINK})[0])

    def test_missing_target_asks(self):
        with patch.object(actions, "ask_user") as ask:
            ok, msg = _run("comms_call_join", {})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("link", ask.call_args[0][0].lower())
            self.assertIn("link", msg.lower())

    def test_name_without_link_asks_no_open(self):
        with patch.object(actions, "ask_user") as ask, \
                patch.object(operators, "run_goal") as rg:
            ok, msg = _run("comms_call_join", {"target": "standup"})
            self.assertFalse(ok)
            ask.assert_called_once()
            self.assertIn("link", msg.lower())
            rg.assert_not_called()

    def test_numeric_code_never_dialed(self):
        with patch.object(actions, "ask_user") as ask, \
                patch.object(operators, "run_goal") as rg:
            ok, _ = _run("comms_call_join", {"target": "123456"})
            self.assertFalse(ok)
            ask.assert_called_once()
            rg.assert_not_called()


class SlotTests(unittest.TestCase):
    def test_email_slots_required(self):
        slots = _by_id("comms_email_send")["slots"]
        for name in ("to", "subject", "body"):
            self.assertIn(name, slots)
            self.assertTrue(slots[name]["required"])
            self.assertTrue(slots[name]["question"])

    def test_event_slots_required(self):
        slots = _by_id("comms_calendar_create")["slots"]
        for name in ("title", "time"):
            self.assertIn(name, slots)
            self.assertTrue(slots[name]["required"])
            self.assertTrue(slots[name]["question"])

    def test_call_target_required(self):
        spec = _by_id("comms_call_join")["slots"]["target"]
        self.assertTrue(spec["required"])
        self.assertTrue(spec["question"])

    def test_readout_slots_need_nothing(self):
        for pid in ("comms_inbox_triage", "comms_calendar_next",
                    "comms_message_read", "comms_otp_copy"):
            self.assertEqual(_by_id(pid)["slots"], {})


class VerifyTests(unittest.TestCase):
    def test_email_verify(self):
        verify = _by_id("comms_email_send")["verify"]
        self.assertTrue(verify(dict(FULL_EMAIL)))
        self.assertFalse(verify({"to": "a@b.com"}))
        self.assertFalse(verify({}))

    def test_event_verify(self):
        verify = _by_id("comms_calendar_create")["verify"]
        self.assertTrue(verify(dict(FULL_EVENT)))
        self.assertFalse(verify({"title": "x"}))
        self.assertFalse(verify({}))

    def test_inbox_verify_uses_screen_text(self):
        verify = _by_id("comms_inbox_triage")["verify"]
        self.assertTrue(verify({"ocr_text": "a\nb"}))
        self.assertFalse(verify({"ocr_text": ""}))

    def test_otp_verify_uses_clipboard(self):
        verify = _by_id("comms_otp_copy")["verify"]
        import pyperclip
        with patch.object(pyperclip, "paste", return_value="code 482913"):
            self.assertTrue(verify({}))
        with patch.object(pyperclip, "paste", return_value="hello"):
            self.assertFalse(verify({}))
        with patch.object(verification, "verify_clipboard", return_value=True):
            self.assertTrue(verify({"code": "482913"}))

    def test_call_verify_link_only(self):
        verify = _by_id("comms_call_join")["verify"]
        self.assertTrue(verify({"target": MEET_LINK}))
        self.assertFalse(verify({"target": "standup"}))
        self.assertFalse(verify({"target": "123456"}))
        self.assertFalse(verify({}))


if __name__ == "__main__":
    unittest.main()

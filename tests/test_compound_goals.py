"""Hermetic tests for compound multi-app goals via operators.run_goal.

All OS-touching primitives (browser/keys/clipboard/OCR/vision/speech) are
mocked. No live network, process spawn, TTS, or GUI automation.
"""
import unittest
from unittest.mock import patch, MagicMock

import actions
import operators
import compound_goals as cg


def _silent_say(*a, **k):
    return None


class ParseOpenAndTypeTests(unittest.TestCase):
    def test_english(self):
        r = cg.parse_open_and_type(
            "open chatgpt in browser and type this hello world",
            "open chatgpt in browser and type this hello world",
        )
        self.assertIsNotNone(r)
        self.assertEqual(r["app"].lower(), "chatgpt")
        self.assertIn("hello world", r["message"].lower())

    def test_english_then_variant(self):
        r = cg.parse_open_and_type(
            "open whatsapp and then type hi there",
            "open whatsapp and then type hi there",
        )
        self.assertEqual(r["app"].lower(), "whatsapp")
        self.assertIn("hi", r["message"].lower())

    def test_hinglish(self):
        r = cg.parse_open_and_type(
            "chatgpt kholo aur ye type karo hello dost",
            "chatgpt kholo aur ye type karo hello dost",
        )
        self.assertIsNotNone(r)
        self.assertEqual(r["app"].lower(), "chatgpt")
        self.assertIn("hello", r["message"].lower())

    def test_devanagari(self):
        r = cg.parse_open_and_type(
            "चैटजीपीटी खोलो और यह टाइप करो नमस्ते दोस्त",
            "चैटजीपीटी खोलो और यह टाइप करो नमस्ते दोस्त",
        )
        self.assertIsNotNone(r)
        self.assertTrue(r["app"])
        self.assertIn("नमस्ते", r["message"])

    def test_rejects_plain_open(self):
        self.assertIsNone(cg.parse_open_and_type("open notepad", "open notepad"))
        self.assertIsNone(cg.parse_open_and_type("type hello", "type hello"))


class ParseSelectRangeTests(unittest.TestCase):
    def test_english(self):
        r = cg.parse_select_range("select text from hello to world", "select text from hello to world")
        self.assertEqual(r, {"start": "hello", "end": "world"})

    def test_english_here_there(self):
        r = cg.parse_select_range("select from here to there", "select from here to there")
        self.assertEqual(r, {"start": "here", "end": "there"})

    def test_hinglish(self):
        r = cg.parse_select_range("hello se world tak select karo", "hello se world tak select karo")
        self.assertEqual(r, {"start": "hello", "end": "world"})

    def test_devanagari(self):
        r = cg.parse_select_range("नमस्ते से दुनिया तक सेलेक्ट करो", "नमस्ते से दुनिया तक सेलेक्ट करो")
        self.assertEqual(r, {"start": "नमस्ते", "end": "दुनिया"})

    def test_rejects_bare_select_all(self):
        self.assertIsNone(cg.parse_select_range("select all", "select all"))


class ParseCopyOpenPasteTests(unittest.TestCase):
    def test_english(self):
        r = cg.parse_copy_open_paste(
            "copy this, open whatsapp, paste in the chatbar",
            "copy this, open whatsapp, paste in the chatbar",
        )
        self.assertIsNotNone(r)
        self.assertEqual(r["app"].lower(), "whatsapp")

    def test_english_chatgpt(self):
        r = cg.parse_copy_open_paste(
            "copy this open chatgpt and paste in the chatbox",
            "copy this open chatgpt and paste in the chatbox",
        )
        self.assertEqual(r["app"].lower(), "chatgpt")

    def test_hinglish(self):
        r = cg.parse_copy_open_paste(
            "ye copy karo, whatsapp kholo, chatbar me paste karo",
            "ye copy karo, whatsapp kholo, chatbar me paste karo",
        )
        self.assertIsNotNone(r)
        self.assertEqual(r["app"].lower(), "whatsapp")

    def test_devanagari(self):
        r = cg.parse_copy_open_paste(
            "यह कॉपी करो, व्हाट्सएप खोलो, चैटबार में पेस्ट करो",
            "यह कॉपी करो, व्हाट्सएप खोलो, चैटबार में पेस्ट करो",
        )
        self.assertIsNotNone(r)
        self.assertTrue(r["app"])

    def test_rejects_missing_paste(self):
        self.assertIsNone(cg.parse_copy_open_paste("copy this and open whatsapp", "copy this and open whatsapp"))


class ParseDocumentTests(unittest.TestCase):
    def test_english_resume(self):
        r = cg.parse_document_goal("make a resume", "make a resume")
        self.assertEqual(r["kind"], "resume")

    def test_english_poster_topic(self):
        r = cg.parse_document_goal("make a poster about diwali", "make a poster about diwali")
        self.assertEqual(r["kind"], "poster")
        self.assertIn("diwali", r["prefill"].get("topic", "").lower())

    def test_hinglish_resume(self):
        r = cg.parse_document_goal("resume banao", "resume banao")
        self.assertEqual(r["kind"], "resume")

    def test_hinglish_poster(self):
        r = cg.parse_document_goal("poster banao", "poster banao")
        self.assertEqual(r["kind"], "poster")

    def test_devanagari_resume(self):
        r = cg.parse_document_goal("रिज्यूमे बनाओ", "रिज्यूमे बनाओ")
        self.assertEqual(r["kind"], "resume")

    def test_devanagari_poster(self):
        r = cg.parse_document_goal("पोस्टर बनाओ", "पोस्टर बनाओ")
        self.assertEqual(r["kind"], "poster")

    def test_rejects_unrelated(self):
        self.assertIsNone(cg.parse_document_goal("open notepad", "open notepad"))


class BuildGoalValidityTests(unittest.TestCase):
    def test_open_and_type_uses_only_known_ops(self):
        goal = cg.build_open_and_type_goal("chatgpt", "hi")
        self.assertEqual(goal["steps"][0], {"scope": "web", "op": "goto", "target": "chatgpt", "text": ""})
        for s in goal["steps"]:
            ok, _ = operators.validate_step(s)
            self.assertTrue(ok, s)

    def test_copy_open_paste_uses_only_known_ops(self):
        goal = cg.build_copy_open_paste_goal("slack")
        ops = [(s["scope"], s["op"]) for s in goal["steps"]]
        self.assertEqual(ops, [
            ("desk", "copy"), ("desk", "open"), ("desk", "wait_window"),
            ("desk", "click_chatbox"), ("desk", "paste"),
        ])
        for s in goal["steps"]:
            self.assertTrue(operators.validate_step(s)[0])

    def test_select_range_single_verified_step(self):
        goal = cg.build_select_range_goal("hello", "world")
        self.assertEqual(len(goal["steps"]), 1)
        self.assertTrue(operators.validate_step(goal["steps"][0])[0])

    def test_document_goals_use_generic_web_ops(self):
        for kind, filled in (("resume", {"name": "A", "role": "B"}),
                             ("poster", {"topic": "Diwali", "size": "A4"})):
            goal = cg.build_document_goal(kind, filled)
            for s in goal["steps"]:
                self.assertTrue(operators.validate_step(s)[0], s)
            scopes_ops = [(s["scope"], s["op"]) for s in goal["steps"]]
            # Generic web flow only + one desk type; no per-app ops.
            self.assertIn(("web", "goto"), scopes_ops)
            self.assertIn(("desk", "type"), scopes_ops)


class OpenAndTypeRunTests(unittest.TestCase):
    def test_happy_path_runs_plan_in_order(self):
        calls = []

        def fake_web(op, target="", text=""):
            calls.append(("web", op, target, text))
            return True

        def fake_desk(op, target="", text=""):
            calls.append(("desk", op, target, text))
            return True

        with patch.object(operators, "web_step", side_effect=fake_web), \
                patch.object(operators, "desk_step", side_effect=fake_desk), \
                patch.object(cg, "_say") as say:
            res = cg.run_open_and_type("chatgpt", "hello")
        self.assertTrue(res["ok"])
        self.assertEqual(res, {"ok": True, "done": 5, "total": 5, "failed_step": None})
        self.assertEqual([c[1] for c in calls], ["goto", "wait_window", "click_chatbox", "type", "press"])
        say.assert_called_once()

    def test_abort_when_chatbox_missing(self):
        with patch.object(operators, "web_step", return_value=True), \
                patch.object(operators, "desk_step", side_effect=[True, False, True, True]), \
                patch.object(cg, "_say") as say:
            res = cg.run_open_and_type("chatgpt", "hi")
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], 2)
        say.assert_called_once()
        self.assertIn("Stopped", say.call_args.args[0])

    def test_abort_when_goto_fails(self):
        with patch.object(operators, "web_step", side_effect=[False]), \
                patch.object(operators, "desk_step") as d, \
                patch.object(cg, "_say"):
            res = cg.run_open_and_type("chatgpt", "hi")
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], 0)
        d.assert_not_called()


class SelectRangeRunTests(unittest.TestCase):
    def _mock_selection_env(self, verify_result=True):
        ctx = {}
        ctx["locate"] = patch.object(
            operators, "_locate_text_coords",
            side_effect=[{"x": 100, "y": 100}, {"x": 300, "y": 120}],
        )
        import pyautogui as _pg
        ctx["move"] = patch.object(_pg, "moveTo")
        ctx["click"] = patch.object(_pg, "click")
        ctx["down"] = patch.object(_pg, "keyDown")
        ctx["up"] = patch.object(_pg, "keyUp")
        ctx["hotkey"] = patch.object(_pg, "hotkey")
        import pyperclip as _pc
        ctx["paste_clip"] = patch.object(_pc, "paste", return_value="before")
        import verification as _v
        ctx["verify"] = patch.object(_v, "verify_clipboard", return_value=verify_result)
        ctx["sleep"] = patch("time.sleep", return_value=None)
        return ctx

    def test_happy_path_via_run_goal(self):
        ctx = self._mock_selection_env(verify_result=True)
        with ctx["locate"], ctx["move"], ctx["click"], ctx["down"], \
                ctx["up"], ctx["hotkey"], ctx["paste_clip"], ctx["verify"], ctx["sleep"], \
                patch.object(cg, "_say"):
            res = cg.run_select_range("hello", "world")
        self.assertTrue(res["ok"])
        self.assertEqual(res["done"], 1)

    def test_abort_when_start_missing(self):
        with patch.object(operators, "_locate_text_coords", return_value=None), \
                patch.object(cg, "_say") as say:
            res = cg.run_select_range("nowhere", "world")
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], 0)
        say.assert_called_once()

    def test_abort_when_end_missing(self):
        with patch.object(operators, "_locate_text_coords",
                          side_effect=[{"x": 1, "y": 1}, None]), \
                patch.object(cg, "_say"):
            res = cg.run_select_range("hello", "nowhere")
        self.assertFalse(res["ok"])

    def test_abort_when_clipboard_unchanged(self):
        ctx = self._mock_selection_env(verify_result=False)
        with ctx["locate"], ctx["move"], ctx["click"], ctx["down"], \
                ctx["up"], ctx["hotkey"], ctx["paste_clip"], ctx["verify"], ctx["sleep"], \
                patch.object(cg, "_say") as say:
            res = cg.run_select_range("hello", "world")
        self.assertFalse(res["ok"])
        say.assert_called_once()


class CopyOpenPasteRunTests(unittest.TestCase):
    def test_happy_path(self):
        with patch.object(operators, "web_step", return_value=True), \
                patch.object(operators, "desk_step", return_value=True), \
                patch.object(cg, "_say") as say:
            res = cg.run_copy_open_paste("whatsapp")
        self.assertTrue(res["ok"])
        self.assertEqual(res["done"], 5)
        say.assert_called_once()
        self.assertIn("whatsapp", say.call_args.args[0].lower())

    def _abort_at(self, idx):
        seq = [True] * 5
        seq[idx] = False
        # run_goal calls desk_step 5 times (all desk scope here)
        with patch.object(operators, "web_step", return_value=True), \
                patch.object(operators, "desk_step", side_effect=seq), \
                patch.object(cg, "_say") as say:
            res = cg.run_copy_open_paste("slack")
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], idx)
        self.assertIn("Stopped", say.call_args.args[0])
        return res

    def test_abort_copy_empty(self):
        self._abort_at(0)

    def test_abort_open_fails(self):
        self._abort_at(1)

    def test_abort_wait_window_fails(self):
        self._abort_at(2)

    def test_abort_chatbox_missing(self):
        self._abort_at(3)

    def test_abort_paste_empty(self):
        self._abort_at(4)

    def test_no_app_specific_branches(self):
        # Same generic plan shape for whatsapp/slack/chatgpt.
        for app in ("whatsapp", "slack", "chatgpt"):
            goal = cg.build_copy_open_paste_goal(app)
            self.assertEqual(goal["steps"][1]["target"], app)
            self.assertEqual(goal["steps"][2]["target"], app)


class DocumentGoalTests(unittest.TestCase):
    def test_happy_path_prefilled_no_questions(self):
        asked = []
        with patch.object(operators, "web_step", return_value=True), \
                patch.object(operators, "desk_step", return_value=True), \
                patch.object(cg, "_say"):
            res = cg.run_document_goal(
                "resume", {"name": "Aman", "role": "Engineer"},
                ask_fn=lambda q: asked.append(q) or "SHOULD-NOT-BE-CALLED",
            )
        self.assertTrue(res["ok"])
        self.assertEqual(asked, [])

    def test_missing_slots_asks_first_question(self):
        seen = []

        def ask_fn(q):
            seen.append(q)
            return ""  # user silent

        with patch.object(cg, "_ask") as ask, \
                patch.object(operators, "web_step") as w, \
                patch.object(operators, "desk_step") as d:
            res = cg.run_document_goal("resume", {}, ask_fn=ask_fn)
        self.assertFalse(res["ok"])
        self.assertIn("name", res["missing"])
        # fill_slots asked the name question; runner re-asked first missing.
        self.assertTrue(any("name" in q.lower() for q in seen))
        ask.assert_called_once()
        w.assert_not_called()
        d.assert_not_called()

    def test_poster_slot_questions_cover_topic_and_size(self):
        seen = []

        def ask_fn(q):
            seen.append(q)
            return "Diwali" if "about" in q.lower() else ""

        with patch.object(cg, "_ask"), \
                patch.object(operators, "web_step", return_value=True), \
                patch.object(operators, "desk_step", return_value=True):
            res = cg.run_document_goal("poster", {}, ask_fn=ask_fn)
        # topic answered, size still missing -> abort with missing size
        self.assertFalse(res["ok"])
        self.assertIn("size", res["missing"])
        # fill_slots asks topic once, size twice (initial + 1 retry).
        self.assertEqual(len(seen), 3)
        self.assertTrue(any("about" in q.lower() for q in seen))
        self.assertTrue(any("size" in q.lower() for q in seen))

    def test_fill_slots_retry_then_missing(self):
        filled, missing = operators.fill_slots(
            {"topic": {"question": "What is the poster about?"}},
            lambda q: "",
            max_retries=0,
        )
        self.assertEqual(missing, ["topic"])
        self.assertEqual(filled, {})


class DispatcherTests(unittest.TestCase):
    def test_routes_open_and_type(self):
        with patch.object(cg, "run_open_and_type", return_value={"ok": True}) as r:
            self.assertTrue(cg.try_compound_goal(
                "open chatgpt in browser and type this hi",
                "open chatgpt in browser and type this hi",
            ))
            r.assert_called_once()

    def test_routes_select_range(self):
        with patch.object(cg, "run_select_range", return_value={"ok": True}) as r:
            self.assertTrue(cg.try_compound_goal("select text from a to b", "select text from a to b"))
            r.assert_called_once()

    def test_routes_copy_open_paste(self):
        with patch.object(cg, "run_copy_open_paste", return_value={"ok": True}) as r:
            self.assertTrue(cg.try_compound_goal(
                "copy this, open slack, paste in the chatbar",
                "copy this, open slack, paste in the chatbar",
            ))
            r.assert_called_once()

    def test_routes_document(self):
        with patch.object(cg, "run_document_goal", return_value={"ok": True}) as r:
            self.assertTrue(cg.try_compound_goal("make a resume", "make a resume"))
            r.assert_called_once()

    def test_returns_none_for_unrelated(self):
        with patch.object(cg, "run_open_and_type") as a, \
                patch.object(cg, "run_select_range") as b, \
                patch.object(cg, "run_copy_open_paste") as c, \
                patch.object(cg, "run_document_goal") as d:
            self.assertIsNone(cg.try_compound_goal("open notepad", "open notepad"))
            a.assert_not_called()
            b.assert_not_called()
            c.assert_not_called()
            d.assert_not_called()


class OperatorNewOpsTests(unittest.TestCase):
    def test_copy_paste_dispatch(self):
        with patch.object(actions, "do_clipboard", return_value=True) as cb:
            self.assertTrue(operators.desk_step("copy"))
            cb.assert_called_with("copy")
        with patch.object(actions, "do_clipboard", return_value=True) as cb:
            self.assertTrue(operators.desk_step("paste"))
            cb.assert_called_with("paste")
        with patch.object(actions, "do_clipboard", return_value=False):
            self.assertFalse(operators.desk_step("copy"))
            self.assertFalse(operators.desk_step("paste"))

    def test_click_chatbox_tries_generic_hints(self):
        with patch.object(actions, "do_ocr_click", side_effect=[False, True]), \
                patch.object(actions, "do_gemini_screen_click", return_value=False, create=True):
            self.assertTrue(operators.desk_step("click_chatbox"))
        with patch.object(actions, "do_ocr_click", return_value=False), \
                patch.object(actions, "do_gemini_screen_click", return_value=False, create=True):
            self.assertFalse(operators.desk_step("click_chatbox"))
        with patch.object(actions, "do_ocr_click", side_effect=[False, True]), \
                patch.object(actions, "do_gemini_screen_click", return_value=False, create=True):
            self.assertTrue(operators.web_step("click_chatbox"))

    def test_validate_new_ops(self):
        self.assertTrue(operators.validate_step({"scope": "desk", "op": "copy"})[0])
        self.assertTrue(operators.validate_step({"scope": "desk", "op": "paste"})[0])
        self.assertTrue(operators.validate_step({"scope": "desk", "op": "select_range"})[0])
        self.assertTrue(operators.validate_step({"scope": "desk", "op": "click_chatbox"})[0])
        self.assertTrue(operators.validate_step({"scope": "web", "op": "click_chatbox"})[0])


class ParseAndRunIntegrationTests(unittest.TestCase):
    def test_open_and_type_stays_atomic(self):
        # Must go through compound-goal, NOT loose compound-local split.
        with patch.object(actions, "do_browser_go") as go, \
                patch.object(actions, "do_wait_window", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions, "do_type") as typ, \
                patch.object(actions, "do_press") as prs, \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "try_brain") as brain, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("open chatgpt in browser and type this hello"))
            go.assert_called_once()
            typ.assert_called_once()
            prs.assert_called_once_with("enter")
            brain.assert_not_called()

    def test_copy_open_paste_atomic(self):
        with patch.object(actions, "do_clipboard", side_effect=[True, True]) as cb, \
                patch.object(actions, "do_open", return_value=True), \
                patch.object(actions, "do_wait_window", return_value=True), \
                patch.object(actions, "do_ocr_click", return_value=True), \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "try_brain") as brain, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("copy this, open slack, paste in the chatbar"))
            self.assertEqual(cb.call_count, 2)
            brain.assert_not_called()

    def test_select_range_atomic(self):
        with patch("win_ocr.find_text_on_screen",
                   side_effect=[{"x": 10, "y": 10, "matched": "a"},
                                {"x": 50, "y": 10, "matched": "b"}]), \
                patch("pyautogui.moveTo"), patch("pyautogui.click"), \
                patch("pyautogui.keyDown"), patch("pyautogui.keyUp"), \
                patch("pyautogui.hotkey"), \
                patch("pyperclip.paste", return_value="old"), \
                patch("verification.verify_clipboard", return_value=True), \
                patch("time.sleep"), \
                patch.object(actions.speaker, "say"), \
                patch.object(actions, "try_brain") as brain, \
                patch.object(actions, "_is_echo_or_loop", return_value=False):
            self.assertTrue(actions.parse_and_run("select text from hello to world"))
            brain.assert_not_called()


if __name__ == "__main__":
    unittest.main()

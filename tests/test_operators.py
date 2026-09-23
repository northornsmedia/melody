import unittest
from unittest.mock import patch

import actions
import operators


class ValidateStepTests(unittest.TestCase):
    def test_valid_web_and_desk(self):
        self.assertEqual(operators.validate_step({"scope": "web", "op": "goto"})[0], True)
        self.assertEqual(operators.validate_step({"scope": "desk", "op": "open"})[0], True)
        self.assertEqual(operators.validate_step({"scope": "desktop", "op": "focus"})[0], True)

    def test_invalid(self):
        self.assertEqual(operators.validate_step({"scope": "web", "op": "fly"})[0], False)
        self.assertEqual(operators.validate_step({"scope": "mars", "op": "goto"})[0], False)
        self.assertEqual(operators.validate_step({})[0], False)
        self.assertEqual(operators.validate_step("goto")[0], False)


class WebStepTests(unittest.TestCase):
    def test_goto_dispatches(self):
        with patch.object(actions, "do_browser_go") as go:
            self.assertTrue(operators.web_step("goto", "x.com"))
            go.assert_called_once_with("x.com")

    def test_goto_empty_fails_without_touching_browser(self):
        with patch.object(actions, "do_browser_go") as go:
            self.assertFalse(operators.web_step("goto", ""))
            go.assert_not_called()

    def test_click_text_uses_ocr_first(self):
        with patch.object(actions, "do_ocr_click", return_value=True) as ocr:
            self.assertTrue(operators.web_step("click_text", "Submit"))
            ocr.assert_called_once_with("Submit")

    def test_click_text_falls_back_to_vision(self):
        with patch.object(actions, "do_ocr_click", return_value=False), \
                patch.object(actions, "do_gemini_screen_click", return_value=True, create=True) as vis:
            self.assertTrue(operators.web_step("click_text", "Submit"))
            vis.assert_called_once_with("Submit")

    def test_unknown_op(self):
        self.assertFalse(operators.web_step("fly", "x"))


class DeskStepTests(unittest.TestCase):
    def test_open_verifies_window(self):
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions, "do_wait_window", return_value=True) as waited:
            self.assertTrue(operators.desk_step("open", "notepad"))
            opened.assert_called_once_with("notepad")
            waited.assert_called_once_with("notepad", timeout=3.0)

    def test_open_reports_failed_window(self):
        with patch.object(actions, "do_open"), \
                patch.object(actions, "do_wait_window", return_value=False):
            self.assertFalse(operators.desk_step("open", "nope"))

    def test_focus_returns_real_status(self):
        with patch.object(actions, "activate_app_window", return_value=True):
            self.assertTrue(operators.desk_step("focus", "chrome"))
        with patch.object(actions, "activate_app_window", return_value=False):
            self.assertFalse(operators.desk_step("focus", "chrome"))

    def test_press_and_type(self):
        with patch.object(actions, "do_press") as pr:
            self.assertTrue(operators.desk_step("press", text="enter"))
            pr.assert_called_once_with("enter")
        with patch.object(actions, "do_type") as ty:
            self.assertTrue(operators.desk_step("type", text="hi"))
            ty.assert_called_once_with("hi")


class RunGoalTests(unittest.TestCase):
    def test_all_steps_run_in_order(self):
        calls = []

        def fake(scope_op_target_text):
            calls.append(scope_op_target_text)
            return True

        with patch.object(operators, "web_step", side_effect=lambda o, t="", x="": calls.append(("web", o)) or True), \
                patch.object(operators, "desk_step", side_effect=lambda o, t="", x="": calls.append(("desk", o)) or True):
            res = operators.run_goal({"name": "demo", "steps": [
                {"scope": "web", "op": "goto", "target": "x.com"},
                {"scope": "desk", "op": "focus", "target": "chrome"},
                {"scope": "web", "op": "refresh"},
            ]})
        self.assertEqual(res, {"ok": True, "done": 3, "total": 3, "failed_step": None})
        self.assertEqual(calls, [("web", "goto"), ("desk", "focus"), ("web", "refresh")])

    def test_stops_at_first_failure(self):
        with patch.object(operators, "web_step", side_effect=[True, False, True]) as w, \
                patch.object(operators, "desk_step") as d:
            res = operators.run_goal({"steps": [
                {"scope": "web", "op": "goto"},
                {"scope": "web", "op": "click_text"},
                {"scope": "desk", "op": "focus"},
            ]})
        self.assertFalse(res["ok"])
        self.assertEqual((res["done"], res["failed_step"]), (1, 1))
        d.assert_not_called()

    def test_invalid_step_stops_with_report(self):
        res = operators.run_goal({"steps": [{"scope": "web", "op": "fly"}]})
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], 0)


class FillSlotsTests(unittest.TestCase):
    def test_prefilled_pass_through_without_asking(self):
        asked = []
        filled, missing = operators.fill_slots(
            {"size": {"question": "What size?", "value": "1080x1080"}},
            lambda q: asked.append(q) or "x")
        self.assertEqual((filled, missing), ({"size": "1080x1080"}, []))
        self.assertEqual(asked, [])

    def test_asks_then_defaults_then_missing(self):
        filled, missing = operators.fill_slots(
            {"a": {"question": "Qa?"}, "b": {"question": "Qb?"}, "c": {"question": "Qc?"}},
            lambda q: "ans" if "Qa" in q else "",
            defaults={"b": "dflt"}, max_retries=0)
        self.assertEqual(filled, {"a": "ans", "b": "dflt"})
        self.assertEqual(missing, ["c"])

    def test_ask_fn_crash_never_raises(self):
        def boom(q):
            raise RuntimeError("mic dead")
        filled, missing = operators.fill_slots({"a": {"question": "Q?"}}, boom)
        self.assertEqual((filled, missing), ({}, ["a"]))


if __name__ == "__main__":
    unittest.main()

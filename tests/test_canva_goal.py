import unittest
from unittest.mock import patch

import actions


class ParseCanvaGoalTests(unittest.TestCase):
    def test_english_full(self):
        self.assertEqual(actions._parse_canva_goal("make a birthday post for Aarav"),
                         {"dtype": "birthday", "dtext": "Aarav"})

    def test_english_bare_type(self):
        self.assertEqual(actions._parse_canva_goal("make a poster")["dtype"], "poster")

    def test_hinglish(self):
        self.assertEqual(actions._parse_canva_goal("poster banao sale"),
                         {"dtype": "poster", "dtext": "sale"})

    def test_non_canva_none(self):
        for t in ["open notepad", "play despacito", "what is 12 times 12", "make dinner"]:
            self.assertIsNone(actions._parse_canva_goal(t), t)


class CanvaFlowTests(unittest.TestCase):
    def setUp(self):
        self._pending = (actions._PENDING_CANVA, actions._PENDING_CONTEXT,
                         actions._PENDING_QUESTION, actions._PENDING_TIME)
        actions._PENDING_CANVA = None
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def tearDown(self):
        (actions._PENDING_CANVA, actions._PENDING_CONTEXT,
         actions._PENDING_QUESTION, actions._PENDING_TIME) = self._pending

    def _ok_goal(self, mock_run):
        mock_run.return_value = {"ok": True, "done": 5, "total": 5, "failed_step": None}
        return mock_run

    def test_full_spec_runs_design(self):
        import operators
        with patch.object(operators, "run_goal") as run, \
                patch.object(actions, "is_login_wall_present", return_value=False), \
                patch.object(actions, "_await_new_download", return_value="post.png"), \
                patch.object(actions.speaker, "say") as say:
            self._ok_goal(run)
            self.assertTrue(actions.parse_and_run("make a birthday post for Aarav"))
            self.assertTrue(any("post.png" in str(c) for c in say.call_args_list))

    def test_missing_text_asks_then_runs(self):
        import operators
        with patch.object(operators, "run_goal") as run, \
                patch.object(actions, "is_login_wall_present", return_value=False), \
                patch.object(actions, "_await_new_download", return_value="x.png"), \
                patch.object(actions.speaker, "say"):
            self._ok_goal(run)
            self.assertTrue(actions.parse_and_run("make a poster"))
            self.assertEqual(actions._PENDING_CONTEXT, "canva_text")
            self.assertTrue(actions.parse_and_run("SALE 50% OFF"))
            texts = [c.args[0] for c in run.call_args_list]
            self.assertTrue(any("SALE 50% OFF" in str(t) for t in texts))

    def test_missing_type_asks_then_continues(self):
        import time

        def fake_ask(q, context=None):
            actions._PENDING_CONTEXT = context
            actions._PENDING_QUESTION = q
            actions._PENDING_TIME = time.time()

        with patch.object(actions.speaker, "say"):
            with patch.object(actions, "ask_user", side_effect=fake_ask) as ask:
                self.assertTrue(actions.parse_and_run("make a design"))
                ask.assert_called_once()
                self.assertEqual(actions._PENDING_CONTEXT, "canva_type")

    def test_login_wall_stops_honestly(self):
        import operators
        with patch.object(operators, "run_goal") as run, \
                patch.object(actions, "is_login_wall_present", return_value=True), \
                patch.object(actions, "do_canva_login", return_value=False), \
                patch.object(actions.speaker, "say") as say:
            self._ok_goal(run)
            self.assertTrue(actions.parse_and_run("make a logo for Ark"))
            self.assertTrue(any("login" in str(c).lower() for c in say.call_args_list))

    def test_stuck_template_aborts_truthfully(self):
        import operators
        with patch.object(operators, "run_goal", return_value={"ok": False, "done": 1, "total": 5, "failed_step": 1}), \
                patch.object(actions.speaker, "say") as say:
            self.assertTrue(actions.parse_and_run("make a banner for gym"))
            self.assertTrue(any("stuck" in str(c).lower() for c in say.call_args_list))

    def test_canva_beats_powers_dispatcher(self):
        import operators
        with patch.object(operators, "run_goal") as run, \
                patch.object(actions, "is_login_wall_present", return_value=False), \
                patch.object(actions, "_await_new_download", return_value="x.png"), \
                patch.object(actions, "try_powers_dispatcher") as disp, \
                patch.object(actions.speaker, "say"):
            self._ok_goal(run)
            actions.parse_and_run("make a post for gym")
            disp.assert_not_called()


if __name__ == "__main__":
    unittest.main()

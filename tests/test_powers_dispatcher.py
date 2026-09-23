import unittest
from unittest.mock import patch

import actions


def _fake_power(pid="t_demo", patterns=None, slots=None, run_result=(True, "done")):
    from unittest.mock import Mock
    return {
        "id": pid,
        "phrases": {"en": patterns or [r"^frobnicate the (?P<widget>.+)$"]},
        "slots": slots or {},
        "run": Mock(return_value=run_result),
    }


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self._cache = actions._POWERS_CACHE
        self._pending = (actions._PENDING_POWER, actions._PENDING_CONTEXT,
                         actions._PENDING_QUESTION, actions._PENDING_TIME)
        actions._PENDING_POWER = None
        actions._PENDING_CONTEXT = None
        actions._PENDING_QUESTION = None
        actions._PENDING_TIME = 0.0

    def tearDown(self):
        actions._POWERS_CACHE = self._cache
        (actions._PENDING_POWER, actions._PENDING_CONTEXT,
         actions._PENDING_QUESTION, actions._PENDING_TIME) = self._pending

    def test_legacy_path_wins_over_powers(self):
        actions._POWERS_CACHE = [_fake_power(patterns=[r"open notepad"])]
        with patch.object(actions, "do_open") as opened, \
                patch.object(actions.speaker, "say"):
            self.assertTrue(actions.parse_and_run("open notepad"))
            opened.assert_called_once_with("notepad")

    def test_power_handles_new_phrase_with_params(self):
        p = _fake_power()
        actions._POWERS_CACHE = [p]
        with patch.object(actions.speaker, "say"):
            self.assertTrue(actions.parse_and_run("frobnicate the gizmo"))
        p["run"].assert_called_once_with({"widget": "gizmo"})

    def test_no_match_falls_through(self):
        actions._POWERS_CACHE = [_fake_power()]
        with patch.object(actions, "try_jev_router", return_value=None), \
                patch.object(actions, "try_brain", return_value=False), \
                patch.object(actions.speaker, "say"):
            self.assertTrue(actions.parse_and_run("blorple snarf wobble"))
            p = actions._POWERS_CACHE[0]
            p["run"].assert_not_called()

    def test_missing_required_slot_asks_then_fulfills(self):
        import time
        p = _fake_power(slots={"widget": {"question": "Which widget?", "required": True}},
                        patterns=[r"^frob$"])
        actions._POWERS_CACHE = [p]

        def fake_ask(q, context=None):
            actions._PENDING_CONTEXT = context
            actions._PENDING_QUESTION = q
            actions._PENDING_TIME = time.time()

        with patch.object(actions.speaker, "say"):
            with patch.object(actions, "ask_user", side_effect=fake_ask) as ask:
                self.assertTrue(actions.parse_and_run("frob"))
                ask.assert_called_once_with("Which widget?", context="power_slot")
            self.assertEqual(actions._PENDING_CONTEXT, "power_slot")
            self.assertTrue(actions.parse_and_run("gizmo"))
        p["run"].assert_called_once_with({"widget": "gizmo"})
        self.assertIsNone(actions._PENDING_CONTEXT)

    def test_run_exception_stays_handled(self):
        from unittest.mock import Mock
        p = _fake_power()
        p["run"] = Mock(side_effect=RuntimeError("boom"))
        actions._POWERS_CACHE = [p]
        with patch.object(actions.speaker, "say"):
            self.assertTrue(actions.parse_and_run("frobnicate the gizmo"))

    def test_bad_regex_pattern_never_crashes(self):
        actions._POWERS_CACHE = [_fake_power(patterns=["([unclosed"])]
        with patch.object(actions, "try_jev_router", return_value=None), \
                patch.object(actions, "try_brain", return_value=False), \
                patch.object(actions.speaker, "say"):
            self.assertTrue(actions.parse_and_run("frobnicate the gizmo"))


if __name__ == "__main__":
    unittest.main()

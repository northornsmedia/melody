"""Hermetic tests for powers/dev.py.

All shell/process/network/clipboard touchpoints are mocked:
actions.do_shell, actions.do_open, pyperclip, urllib.request.urlopen.
No real git/docker/netstat/taskkill/browser/network calls.
"""
import re
import unittest
from unittest.mock import MagicMock, patch

import actions
import powers.dev as dev


def _power(pid):
    for p in dev.get_powers():
        if p["id"] == pid:
            return p
    raise AssertionError(f"missing power {pid}")


def _run(pid, params):
    return _power(pid)["run"](params or {})


class PowerShapeTests(unittest.TestCase):
    def test_get_powers_schema(self):
        powers = dev.get_powers()
        self.assertGreaterEqual(len(powers), 10)
        ids = [p["id"] for p in powers]
        self.assertEqual(len(ids), len(set(ids)))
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
            for name, spec in p["slots"].items():
                self.assertIn("question", spec)
                self.assertIn("required", spec)

    def test_match_helpers_exist(self):
        self.assertTrue(callable(dev.match_power))
        self.assertTrue(callable(dev.match_power_id))


class PhraseMatchingTests(unittest.TestCase):
    def _assert_match(self, text, pid):
        self.assertEqual(dev.match_power_id(text), pid, f"text={text!r}")

    def test_git_phrases(self):
        self._assert_match("git status", "dev_git_status")
        self._assert_match("show git status", "dev_git_status")
        self._assert_match("git status dikhao", "dev_git_status")
        self._assert_match("गिट स्टेटस दिखाओ", "dev_git_status")
        self._assert_match("git commit", "dev_git_commit")
        self._assert_match("commit my changes", "dev_git_commit")
        self._assert_match("git push", "dev_git_push")
        self._assert_match("push my code", "dev_git_push")
        self._assert_match("git pull", "dev_git_pull")
        self._assert_match("pull latest", "dev_git_pull")

    def test_ide_phrases(self):
        self._assert_match("open this project in vs code", "dev_open_vscode")
        self._assert_match("launch vs code", "dev_open_vscode")
        self._assert_match("vs code mein project kholo", "dev_open_vscode")
        self._assert_match("वीएस कोड में खोलो", "dev_open_vscode")
        self._assert_match("open this project in antigravity", "dev_open_antigravity")
        self._assert_match("launch antigravity", "dev_open_antigravity")
        self._assert_match("एंटीग्रैविटी में खोलो", "dev_open_antigravity")

    def test_run_build_test_phrases(self):
        self._assert_match("run this project", "dev_run_project")
        self._assert_match("npm start", "dev_run_project")
        self._assert_match("project run karo", "dev_run_project")
        self._assert_match("प्रोजेक्ट रन करो", "dev_run_project")
        self._assert_match("build this project", "dev_build_project")
        self._assert_match("npm run build", "dev_build_project")
        self._assert_match("प्रोजेक्ट बिल्ड करो", "dev_build_project")
        self._assert_match("run tests", "dev_test_project")
        self._assert_match("npm test", "dev_test_project")
        self._assert_match("प्रोजेक्ट का टेस्ट करो", "dev_test_project")

    def test_port_localhost_phrases(self):
        self._assert_match("free port 3000", "dev_free_port")
        self._assert_match("kill process on port 8080", "dev_free_port")
        self._assert_match("पोर्ट 3000 फ्री करो", "dev_free_port")
        self._assert_match("open localhost 3000", "dev_localhost_open")
        self._assert_match("open localhost", "dev_localhost_open")
        self._assert_match("लोकलहोस्ट खोलो", "dev_localhost_open")

    def test_json_regex_phrases(self):
        self._assert_match("pretty print json", "dev_json_pretty")
        self._assert_match("format the json", "dev_json_pretty")
        self._assert_match("जेसन फॉर्मेट करो", "dev_json_pretty")
        self._assert_match("test my regex", "dev_regex_test")
        self._assert_match("regex test karo", "dev_regex_test")
        self._assert_match("रेजेक्स टेस्ट करो", "dev_regex_test")

    def test_docker_phrases(self):
        self._assert_match("list docker containers", "dev_docker_list")
        self._assert_match("docker ps", "dev_docker_list")
        self._assert_match("डॉकर कंटेनर दिखाओ", "dev_docker_list")
        self._assert_match("docker stop myapp", "dev_docker_stop")
        self._assert_match("stop container myapp", "dev_docker_stop")
        self._assert_match("docker logs myapp", "dev_docker_logs")
        self._assert_match("show container logs", "dev_docker_logs")

    def test_speedtest_phrases(self):
        self._assert_match("speed test", "dev_speedtest")
        self._assert_match("check my wifi speed", "dev_speedtest")
        self._assert_match("wifi speed check karo", "dev_speedtest")
        self._assert_match("वाईफाई स्पीड चेक करो", "dev_speedtest")

    def test_no_match(self):
        self.assertIsNone(dev.match_power_id("play some jazz music please"))
        self.assertIsNone(dev.match_power_id(""))
        self.assertIsNone(dev.match_power(""))


class SlotMetadataTests(unittest.TestCase):
    def test_required_slots(self):
        self.assertTrue(_power("dev_git_commit")["slots"]["message"]["required"])
        self.assertTrue(_power("dev_free_port")["slots"]["port"]["required"])
        self.assertTrue(_power("dev_regex_test")["slots"]["pattern"]["required"])
        self.assertFalse(_power("dev_regex_test")["slots"]["sample"]["required"])
        self.assertTrue(_power("dev_docker_stop")["slots"]["container"]["required"])
        self.assertTrue(_power("dev_docker_logs")["slots"]["container"]["required"])
        self.assertFalse(_power("dev_localhost_open")["slots"]["port"]["required"])
        self.assertFalse(_power("dev_open_vscode")["slots"]["path"]["required"])

    def test_missing_required_slot_fails_without_shell(self):
        with patch.object(actions, "do_shell") as sh:
            ok, msg = _run("dev_git_commit", {})
            self.assertFalse(ok)
            sh.assert_not_called()
        with patch.object(actions, "do_shell") as sh:
            ok, _ = _run("dev_free_port", {})
            self.assertFalse(ok)
            sh.assert_not_called()
        with patch.object(actions, "do_shell") as sh:
            ok, _ = _run("dev_docker_stop", {})
            self.assertFalse(ok)
            sh.assert_not_called()
        ok, _ = _run("dev_regex_test", {})
        self.assertFalse(ok)


class GitRunTests(unittest.TestCase):
    def test_status_ok(self):
        with patch.object(actions, "do_shell", return_value="## main\n M foo.py") as sh:
            ok, msg = _run("dev_git_status", {})
            self.assertTrue(ok)
            sh.assert_called_once()
            self.assertIn("git status", sh.call_args[0][0])

    def test_status_clean(self):
        with patch.object(actions, "do_shell", return_value=""):
            ok, msg = _run("dev_git_status", {})
            self.assertTrue(ok)
            self.assertIn("clean", msg.lower())

    def test_status_not_a_repo(self):
        with patch.object(actions, "do_shell", return_value="fatal: not a git repository"):
            ok, _ = _run("dev_git_status", {})
            self.assertFalse(ok)

    def test_status_shell_crash(self):
        with patch.object(actions, "do_shell", side_effect=RuntimeError("boom")):
            ok, _ = _run("dev_git_status", {})
            self.assertFalse(ok)

    def test_commit_ok(self):
        with patch.object(actions, "do_shell", return_value="[main abc123] fix") as sh:
            ok, msg = _run("dev_git_commit", {"message": "fix bug"})
            self.assertTrue(ok)
            self.assertIn("fix bug", sh.call_args[0][0])

    def test_commit_missing_message(self):
        with patch.object(actions, "do_shell") as sh:
            ok, _ = _run("dev_git_commit", {})
            self.assertFalse(ok)
            sh.assert_not_called()

    def test_commit_nothing_to_commit(self):
        with patch.object(actions, "do_shell", return_value="nothing to commit, working tree clean"):
            ok, _ = _run("dev_git_commit", {"message": "x"})
            self.assertFalse(ok)

    def test_push_pull_ok_fail(self):
        with patch.object(actions, "do_shell", return_value="Everything up-to-date"):
            self.assertTrue(_run("dev_git_push", {})[0])
        with patch.object(actions, "do_shell", return_value="fatal: no upstream"):
            self.assertFalse(_run("dev_git_push", {})[0])
        with patch.object(actions, "do_shell", return_value="Already up to date."):
            self.assertTrue(_run("dev_git_pull", {})[0])
        with patch.object(actions, "do_shell", return_value="error: conflict"):
            self.assertFalse(_run("dev_git_pull", {})[0])


class WorkspaceRunTests(unittest.TestCase):
    def test_open_vscode_uses_param_path(self):
        with patch.object(actions, "do_shell", return_value="") as sh:
            ok, msg = _run("dev_open_vscode", {"path": r"C:\proj"})
            self.assertTrue(ok)
            self.assertIn("code", sh.call_args[0][0])
            self.assertIn(r"C:\proj", sh.call_args[0][0])

    def test_open_vscode_session_fallback(self):
        fake = MagicMock()
        fake.last_path = None
        fake.last_folder = None
        fake.last_project = r"D:\sessproj"
        fake.last_workspace = None
        fake.project_path = None
        fake.workspace = None
        fake.cwd = None
        fake.last_dir = None
        fake.last_file_path = None
        with patch.object(actions, "SESSION", fake), \
                patch.object(actions, "do_shell", return_value="") as sh:
            ok, _ = _run("dev_open_vscode", {})
            self.assertTrue(ok)
            self.assertIn(r"D:\sessproj", sh.call_args[0][0])

    def test_open_vscode_fail(self):
        with patch.object(actions, "do_shell", return_value="'code' is not recognized"):
            ok, _ = _run("dev_open_vscode", {"path": r"C:\x"})
            self.assertFalse(ok)
        with patch.object(actions, "do_shell", side_effect=OSError("nope")):
            ok, _ = _run("dev_open_vscode", {"path": r"C:\x"})
            self.assertFalse(ok)

    def test_open_antigravity_ok_fail(self):
        with patch.object(actions, "do_shell", return_value="") as sh:
            ok, _ = _run("dev_open_antigravity", {"path": r"C:\proj"})
            self.assertTrue(ok)
            self.assertIn("antigravity", sh.call_args[0][0].lower())
        with patch.object(actions, "do_shell", return_value="error: failed"):
            self.assertFalse(_run("dev_open_antigravity", {"path": r"C:\x"})[0])

    def test_run_build_test_shortcuts(self):
        with patch.object(actions, "do_shell", return_value="started") as sh:
            ok, _ = _run("dev_run_project", {"path": r"C:\p"})
            self.assertTrue(ok)
            self.assertIn("npm start", sh.call_args[0][0])
        with patch.object(actions, "do_shell", return_value="built") as sh:
            ok, _ = _run("dev_build_project", {"path": r"C:\p"})
            self.assertTrue(ok)
            self.assertIn("npm run build", sh.call_args[0][0])
        with patch.object(actions, "do_shell", return_value="passing") as sh:
            ok, _ = _run("dev_test_project", {"path": r"C:\p"})
            self.assertTrue(ok)
            self.assertIn("npm test", sh.call_args[0][0])
        with patch.object(actions, "do_shell", return_value="error: failed"):
            self.assertFalse(_run("dev_run_project", {"path": r"C:\p"})[0])
            self.assertFalse(_run("dev_build_project", {"path": r"C:\p"})[0])
            self.assertFalse(_run("dev_test_project", {"path": r"C:\p"})[0])


class FreePortTests(unittest.TestCase):
    NETSTAT = "  TCP    0.0.0.0:3000    0.0.0.0:0    LISTENING    1234\n"

    def test_free_port_ok(self):
        with patch.object(actions, "do_shell", side_effect=[self.NETSTAT, "SUCCESS: PID 1234 terminated"]) as sh:
            ok, msg = _run("dev_free_port", {"port": "3000"})
            self.assertTrue(ok)
            self.assertIn("1234", msg)
            self.assertEqual(sh.call_count, 2)
            self.assertIn("netstat", sh.call_args_list[0][0][0].lower())
            self.assertIn("taskkill", sh.call_args_list[1][0][0].lower())

    def test_free_port_no_process(self):
        with patch.object(actions, "do_shell", return_value=""):
            ok, msg = _run("dev_free_port", {"port": 9999})
            self.assertFalse(ok)
            self.assertIn("No process", msg)

    def test_free_port_kill_fails(self):
        with patch.object(actions, "do_shell", side_effect=[self.NETSTAT, "ERROR: not found"]):
            ok, _ = _run("dev_free_port", {"port": 3000})
            self.assertFalse(ok)

    def test_free_port_bad_port(self):
        with patch.object(actions, "do_shell") as sh:
            self.assertFalse(_run("dev_free_port", {"port": "abc"})[0])
            self.assertFalse(_run("dev_free_port", {})[0])
            sh.assert_not_called()


class LocalhostTests(unittest.TestCase):
    def test_open_ok(self):
        with patch.object(actions, "do_open", return_value=True) as op:
            ok, msg = _run("dev_localhost_open", {"port": 5173})
            self.assertTrue(ok)
            op.assert_called_once_with("http://localhost:5173")

    def test_open_default_port(self):
        with patch.object(actions, "do_open", return_value=True) as op:
            ok, _ = _run("dev_localhost_open", {})
            self.assertTrue(ok)
            op.assert_called_once_with("http://localhost:3000")

    def test_open_fail(self):
        with patch.object(actions, "do_open", return_value=False):
            self.assertFalse(_run("dev_localhost_open", {"port": 3000})[0])
        with patch.object(actions, "do_open", side_effect=RuntimeError("x")):
            self.assertFalse(_run("dev_localhost_open", {"port": 3000})[0])


class JsonPrettyTests(unittest.TestCase):
    def test_ok(self):
        import pyperclip
        with patch.object(pyperclip, "paste", return_value='{"b":1,"a":2}'), \
                patch.object(pyperclip, "copy") as cp:
            ok, msg = _run("dev_json_pretty", {})
            self.assertTrue(ok)
            cp.assert_called_once()
            self.assertIn("\n", cp.call_args[0][0])

    def test_invalid_json(self):
        import pyperclip
        with patch.object(pyperclip, "paste", return_value="not json{{"):
            ok, msg = _run("dev_json_pretty", {})
            self.assertFalse(ok)
            self.assertIn("not valid", msg.lower())

    def test_empty_clipboard(self):
        import pyperclip
        with patch.object(pyperclip, "paste", return_value="   "):
            ok, _ = _run("dev_json_pretty", {})
            self.assertFalse(ok)

    def test_verify(self):
        import pyperclip
        fn = _power("dev_json_pretty").get("verify")
        self.assertTrue(callable(fn))
        with patch.object(pyperclip, "paste", return_value='{"a":1}'):
            self.assertTrue(fn({}))
        with patch.object(pyperclip, "paste", return_value="nope"):
            self.assertFalse(fn({}))


class RegexTesterTests(unittest.TestCase):
    def test_found(self):
        ok, msg = _run("dev_regex_test", {"pattern": r"\d+", "sample": "abc 123 def 456"})
        self.assertTrue(ok)
        self.assertIn("2", msg)

    def test_zero_matches_still_ok(self):
        ok, msg = _run("dev_regex_test", {"pattern": r"zzz", "sample": "abc"})
        self.assertTrue(ok)
        self.assertIn("0", msg)

    def test_invalid_pattern(self):
        ok, msg = _run("dev_regex_test", {"pattern": "([", "sample": "abc"})
        self.assertFalse(ok)
        self.assertIn("Invalid", msg)

    def test_clipboard_fallback(self):
        import pyperclip
        with patch.object(pyperclip, "paste", return_value="hello 42"):
            ok, msg = _run("dev_regex_test", {"pattern": r"\d+"})
            self.assertTrue(ok)
            self.assertIn("1", msg)

    def test_missing_inputs(self):
        self.assertFalse(_run("dev_regex_test", {})[0])
        import pyperclip
        with patch.object(pyperclip, "paste", return_value=""):
            self.assertFalse(_run("dev_regex_test", {"pattern": r"x"})[0])


class DockerTests(unittest.TestCase):
    def test_list_ok_empty_fail(self):
        with patch.object(actions, "do_shell", return_value="webapp Up"):
            ok, _ = _run("dev_docker_list", {})
            self.assertTrue(ok)
        with patch.object(actions, "do_shell", return_value=""):
            ok, msg = _run("dev_docker_list", {})
            self.assertTrue(ok)
            self.assertIn("No running", msg)
        with patch.object(actions, "do_shell", return_value="error: cannot connect"):
            self.assertFalse(_run("dev_docker_list", {})[0])
        with patch.object(actions, "do_shell", side_effect=OSError("x")):
            self.assertFalse(_run("dev_docker_list", {})[0])

    def test_stop_ok_fail(self):
        with patch.object(actions, "do_shell", return_value="myapp") as sh:
            ok, _ = _run("dev_docker_stop", {"container": "myapp"})
            self.assertTrue(ok)
            self.assertIn("docker stop", sh.call_args[0][0])
        with patch.object(actions, "do_shell", return_value="Error: No such container"):
            self.assertFalse(_run("dev_docker_stop", {"container": "nope"})[0])
        with patch.object(actions, "do_shell") as sh:
            self.assertFalse(_run("dev_docker_stop", {})[0])
            sh.assert_not_called()

    def test_logs_ok_fail(self):
        with patch.object(actions, "do_shell", return_value="line1\nline2") as sh:
            ok, _ = _run("dev_docker_logs", {"container": "web"})
            self.assertTrue(ok)
            self.assertIn("--tail", sh.call_args[0][0])
        with patch.object(actions, "do_shell", return_value="Error: No such container"):
            self.assertFalse(_run("dev_docker_logs", {"container": "web"})[0])
        with patch.object(actions, "do_shell") as sh:
            self.assertFalse(_run("dev_docker_logs", {})[0])
            sh.assert_not_called()


class SpeedtestTests(unittest.TestCase):
    def _fake_resp(self, payload=b"x" * 1000000):
        m = MagicMock()
        m.__enter__.return_value = m
        m.__exit__.return_value = False
        m.read.return_value = payload
        return m

    def test_ok(self):
        import urllib.request
        with patch.object(urllib.request, "urlopen", return_value=self._fake_resp()) as uo:
            ok, msg = _run("dev_speedtest", {})
            self.assertTrue(ok)
            self.assertIn("Mbps", msg)
            # timeout-guarded single measurement
            _, kwargs = uo.call_args
            self.assertIn("timeout", kwargs)

    def test_network_fail(self):
        import urllib.request
        with patch.object(urllib.request, "urlopen", side_effect=OSError("offline")):
            ok, msg = _run("dev_speedtest", {})
            self.assertFalse(ok)

    def test_empty_data(self):
        import urllib.request
        with patch.object(urllib.request, "urlopen", return_value=self._fake_resp(b"")):
            ok, _ = _run("dev_speedtest", {})
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

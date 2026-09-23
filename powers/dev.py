"""Melody dev powers — developer workflow shortcuts.

Plain-English git, VS Code / Antigravity project openers, run/build/test
shortcuts, free-a-port, localhost opener, JSON pretty-print, regex tester,
docker helpers, and wifi speed-test.

All behaviour reuses existing helpers by import (actions.do_shell /
actions.do_open / verification.*). No new pip dependencies, no secrets.
Workspace-aware: project path resolves from params, then SESSION last
paths where available, then cwd.
"""

import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import actions
import verification  # noqa: F401  (parity with powers/browser.py)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _short(text: str, limit: int = 160) -> str:
    """First line truncated for short spoken results."""
    try:
        line = str(text or "").strip().splitlines()[0] if str(text or "").strip() else ""
    except Exception:
        line = str(text or "")[:limit]
    line = re.sub(r"\s+", " ", line).strip()
    if len(line) > limit:
        return line[:limit].rstrip() + "…"
    return line or ""


def _get_session_value(*names: str) -> Optional[str]:
    """Return first non-empty SESSION attr among names, else None."""
    try:
        sess = getattr(actions, "SESSION", None)
        if sess is None:
            return None
        for n in names:
            try:
                v = getattr(sess, n, None)
            except Exception:
                continue
            if v and str(v).strip():
                return str(v).strip()
    except Exception:
        pass
    return None


def _resolve_workspace(params: Optional[Dict[str, Any]] = None) -> str:
    """Resolve project folder: params -> SESSION last paths -> cwd."""
    p = params or {}
    for k in ("path", "project", "workspace", "folder", "dir", "cwd"):
        try:
            v = p.get(k)
        except Exception:
            v = None
        if v and str(v).strip():
            return str(v).strip()
    sess_val = _get_session_value(
        "last_path", "last_folder", "last_project", "last_workspace",
        "project_path", "workspace", "cwd", "last_dir",
        "last_file_path",
    )
    if sess_val:
        # If SESSION held a file path, use its directory.
        try:
            if os.path.isfile(sess_val):
                return os.path.dirname(os.path.abspath(sess_val))
        except Exception:
            pass
        return sess_val
    try:
        return os.getcwd()
    except Exception:
        return "."


def _parse_port(raw: Any) -> Optional[int]:
    """Parse a TCP port number (1-65565) from str/int, else None."""
    if raw is None:
        return None
    try:
        m = re.search(r"\d+", str(raw))
        if not m:
            return None
        port = int(m.group(0))
        if 1 <= port <= 65535:
            return port
    except Exception:
        pass
    return None


def _shell_ok(output: Any) -> bool:
    """Heuristic: do_shell output without obvious error markers."""
    low = str(output or "").lower()
    if not low.strip():
        return True  # many commands (code, start) print nothing on success
    for marker in ("not recognized", "is not recognized", "command not found",
                   "cannot find", "could not find", "failed", "fatal",
                   "error:", "error ", "exception"):
        if marker in low:
            return False
    return True


def _extract_pids(netstat_out: str, port: int) -> List[str]:
    """Extract PIDs owning :port from Windows netstat -ano output."""
    pids: List[str] = []
    try:
        for line in str(netstat_out or "").splitlines():
            if f":{port}" not in line:
                continue
            m = re.search(r"\s(\d+)\s*$", line.strip())
            if m and m.group(1) not in ("0",):
                if m.group(1) not in pids:
                    pids.append(m.group(1))
    except Exception:
        pass
    return pids


# ---------------------------------------------------------------------------
# run() implementations — each returns (bool, msg), exceptions -> (False,*)
# ---------------------------------------------------------------------------

def _run_git_status(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        out = actions.do_shell("git status --short --branch", speak_output=False)
    except Exception as e:
        return False, f"Git status failed: {e}"
    text = str(out or "").strip()
    low = text.lower()
    if "not a git repository" in low:
        return False, "Not a git repository."
    if low.startswith("fatal"):
        return False, f"Git failed: {_short(text)}"
    if not text:
        return True, "Git status clean."
    return True, f"Git status: {_short(text)}"


def _run_git_commit(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    msg = str(p.get("message") or p.get("msg") or p.get("text") or "").strip()
    if not msg:
        return False, "What commit message?"
    safe = msg.replace('"', "'").replace("\n", " ").strip()[:300]
    if not safe:
        return False, "What commit message?"
    try:
        out = actions.do_shell(f'git commit -m "{safe}"', speak_output=False)
    except Exception as e:
        return False, f"Commit failed: {e}"
    text = str(out or "").strip()
    low = text.lower()
    if "nothing to commit" in low:
        return False, "Nothing to commit."
    if "fatal" in low or "error" in low:
        return False, f"Commit failed: {_short(text)}"
    return True, f"Committed: {_short(safe, 100)}"


def _run_git_push(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        out = actions.do_shell("git push", speak_output=False)
    except Exception as e:
        return False, f"Push failed: {e}"
    text = str(out or "").strip()
    low = text.lower()
    if "fatal" in low or "error" in low or "rejected" in low:
        return False, f"Push failed: {_short(text)}"
    if not text:
        return True, "Pushed."
    return True, f"Pushed: {_short(text)}"


def _run_git_pull(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        out = actions.do_shell("git pull", speak_output=False)
    except Exception as e:
        return False, f"Pull failed: {e}"
    text = str(out or "").strip()
    low = text.lower()
    if "fatal" in low or "error" in low or "conflict" in low:
        return False, f"Pull failed: {_short(text)}"
    if not text:
        return True, "Already up to date."
    return True, f"Pulled: {_short(text)}"


def _run_open_vscode(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    ws = _resolve_workspace(params)
    try:
        out = actions.do_shell(f'code "{ws}"', speak_output=False)
    except Exception as e:
        return False, f"Could not open VS Code: {e}"
    if not _shell_ok(out):
        return False, f"Could not open VS Code: {_short(str(out))}"
    return True, f"Opened {ws} in VS Code."


def _run_open_antigravity(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    ws = _resolve_workspace(params)
    try:
        out = actions.do_shell(f'antigravity "{ws}"', speak_output=False)
    except Exception as e:
        return False, f"Could not open Antigravity: {e}"
    if not _shell_ok(out):
        return False, f"Could not open Antigravity: {_short(str(out))}"
    return True, f"Opened {ws} in Antigravity."


def _run_project_cmd(params: Optional[Dict[str, Any]], cmd: str, label: str) -> Tuple[bool, str]:
    ws = _resolve_workspace(params)
    try:
        out = actions.do_shell(f'cd "{ws}"; {cmd}', speak_output=False)
    except Exception as e:
        return False, f"{label} failed: {e}"
    if not _shell_ok(out):
        return False, f"{label} failed: {_short(str(out))}"
    detail = _short(str(out)) if str(out or "").strip() else label + " started."
    return True, detail


def _run_run_project(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    return _run_project_cmd(params, "npm start", "Run")


def _run_build_project(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    return _run_project_cmd(params, "npm run build", "Build")


def _run_test_project(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    return _run_project_cmd(params, "npm test", "Tests")


def _run_free_port(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    raw = p.get("port", p.get("text", p.get("number", "")))
    port = _parse_port(raw)
    if port is None:
        return False, "Which port should I free?"
    try:
        out = actions.do_shell(f"netstat -ano | findstr :{port}", speak_output=False)
    except Exception as e:
        return False, f"Port scan failed: {e}"
    pids = _extract_pids(str(out or ""), port)
    if not pids:
        return False, f"No process found on port {port}."
    killed: List[str] = []
    last_err = ""
    for pid in pids:
        try:
            res = actions.do_shell(f"taskkill /PID {pid} /F", speak_output=False)
        except Exception as e:
            last_err = str(e)
            continue
        low = str(res or "").lower()
        if "success" in low or not str(res or "").strip() or "terminated" in low:
            killed.append(pid)
        else:
            last_err = _short(str(res))
    if killed:
        return True, f"Freed port {port} (PID {', '.join(killed)})."
    return False, f"Could not kill PID {', '.join(pids)}: {last_err or 'taskkill failed.'}"


def _run_localhost_open(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    raw = p.get("port", p.get("text", p.get("url", 3000)))
    port = _parse_port(raw)
    if port is None:
        port = 3000
    url = f"http://localhost:{port}"
    try:
        ok = actions.do_open(url)
    except Exception as e:
        return False, f"Could not open {url}: {e}"
    if ok:
        return True, f"Opened {url}."
    return False, f"Could not open {url}."


def _run_json_pretty(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        import pyperclip
        raw = str(pyperclip.paste() or "")
    except Exception as e:
        return False, f"Could not read clipboard: {e}"
    if not raw.strip():
        return False, "Clipboard is empty."
    try:
        parsed = json.loads(raw)
    except Exception:
        return False, "Clipboard is not valid JSON."
    try:
        pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
        import pyperclip
        pyperclip.copy(pretty)
    except Exception as e:
        return False, f"Could not format JSON: {e}"
    return True, f"Formatted JSON ({len(pretty)} chars)."


def _verify_json_pretty(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        import pyperclip
        raw = str(pyperclip.paste() or "")
        if not raw.strip():
            return False
        json.loads(raw)
        return True
    except Exception:
        return False


def _run_regex_test(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    pattern = str(p.get("pattern") or p.get("regex") or "").strip()
    if not pattern:
        return False, "What pattern should I test?"
    sample = p.get("sample", p.get("text", p.get("input", "")))
    sample = str(sample or "")
    if not sample.strip():
        try:
            import pyperclip
            sample = str(pyperclip.paste() or "")
        except Exception:
            sample = ""
    if not sample:
        return False, "No text to test against."
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return False, f"Invalid pattern: {e}"
    try:
        matches = rx.findall(sample)
        count = len(matches)
    except Exception as e:
        return False, f"Regex failed: {e}"
    word = "match" if count == 1 else "matches"
    return True, f"Found {count} {word}."


def _run_docker_list(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        out = actions.do_shell("docker ps", speak_output=False)
    except Exception as e:
        return False, f"Docker list failed: {e}"
    text = str(out or "").strip()
    if not text:
        return True, "No running containers."
    low = text.lower()
    if "error" in low or "cannot connect" in low or "is not recognized" in low:
        return False, f"Docker failed: {_short(text)}"
    return True, f"Containers: {_short(text)}"


def _run_docker_stop(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    name = str(p.get("container") or p.get("name") or p.get("target") or "").strip()
    if not name:
        return False, "Which container should I stop?"
    safe = re.sub(r"[^\w.\-]+", "", name)[:128]
    if not safe:
        return False, "Which container should I stop?"
    try:
        out = actions.do_shell(f"docker stop {safe}", speak_output=False)
    except Exception as e:
        return False, f"Stop failed: {e}"
    text = str(out or "").strip()
    if "error" in text.lower() or "no such container" in text.lower():
        return False, f"Stop failed: {_short(text)}"
    return True, f"Stopped {safe}."


def _run_docker_logs(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    name = str(p.get("container") or p.get("name") or p.get("target") or "").strip()
    if not name:
        return False, "Which container logs?"
    safe = re.sub(r"[^\w.\-]+", "", name)[:128]
    if not safe:
        return False, "Which container logs?"
    tail = 50
    try:
        tail = max(1, min(500, int(str(p.get("tail") or 50).strip() or 50)))
    except Exception:
        tail = 50
    try:
        out = actions.do_shell(f"docker logs --tail {tail} {safe}", speak_output=False)
    except Exception as e:
        return False, f"Logs failed: {e}"
    text = str(out or "").strip()
    if "error" in text.lower() or "no such container" in text.lower():
        return False, f"Logs failed: {_short(text)}"
    if not text:
        return True, f"No logs for {safe}."
    return True, f"Logs {safe}: {_short(text)}"


def _run_speedtest(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """Single quick download measurement, timeout-guarded (stdlib only)."""
    url = "https://speed.cloudflare.com/__down?bytes=1000000"
    timeout = 10.0
    try:
        import urllib.request
        start = time.monotonic()
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = resp.read()
        elapsed = time.monotonic() - start
    except Exception as e:
        return False, f"Speed test failed: {e}"
    try:
        nbytes = len(data or b"")
    except Exception:
        nbytes = 0
    if nbytes <= 0:
        return False, "Speed test got no data."
    if elapsed <= 0:
        elapsed = 0.01
    mbps = (nbytes * 8) / elapsed / 1e6
    return True, f"Speed {mbps:.1f} Mbps ({nbytes // 1000} KB in {elapsed:.1f}s)."


# ---------------------------------------------------------------------------
# Power table
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return dev workflow powers.

    Each power: {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
    slots:{name:{question,required}}, run(params)->(bool,msg),
    verify(params)->bool (optional)}.
    """
    return [
        {
            "id": "dev_git_status",
            "description": "Show plain-English git status.",
            "phrases": {
                "en": [r"\bgit\s+status\b", r"\bshow\s+(git\s+)?status\b",
                       r"\bcheck\s+git\s+status\b", r"\bwhat(?:'s| is)\s+(?:my\s+)?(?:git\s+)?status\b"],
                "hi_roman": [r"\bgit\s+status\s+dikhao?\b", r"\bgit\s+ka\s+status\s+(dikhao|batao|check karo)\b"],
                "hi_deva": [r"गिट\s+स्टेटस\s+दिखाओ", r"गिट\s+का\s+स्टेटस\s+बताओ"],
            },
            "slots": {},
            "run": _run_git_status,
        },
        {
            "id": "dev_git_commit",
            "description": "Commit staged changes with a spoken message.",
            "phrases": {
                "en": [r"\bgit\s+commit\b", r"\bcommit\s+(?:with\s+message|message)\b",
                       r"\bcommit\s+my\s+changes?\b", r"\bsave\s+(?:my\s+)?changes?\s+(?:with\s+message\b)?"],
                "hi_roman": [r"\bgit\s+commit\s+karo\b", r"\bchanges?\s+commit\s+karo\b"],
                "hi_deva": [r"गिट\s+कमिट\s+करो", r"चेंजेस\s+कमिट\s+करो"],
            },
            "slots": {"message": {"question": "What commit message?", "required": True}},
            "run": _run_git_commit,
        },
        {
            "id": "dev_git_push",
            "description": "Push commits to the remote.",
            "phrases": {
                "en": [r"\bgit\s+push\b", r"\bpush\s+(?:my\s+)?code\b", r"\bpush\s+my\s+changes?\b",
                       r"\bupload\s+(?:my\s+)?(?:code|changes?)\b"],
                "hi_roman": [r"\bgit\s+push\s+karo\b", r"\bcode\s+push\s+karo\b"],
                "hi_deva": [r"गिट\s+पुश\s+करो", r"कोड\s+पुश\s+करो"],
            },
            "slots": {},
            "run": _run_git_push,
        },
        {
            "id": "dev_git_pull",
            "description": "Pull latest commits from the remote.",
            "phrases": {
                "en": [r"\bgit\s+pull\b", r"\bpull\s+(?:latest|changes?)?\b",
                       r"\bdownload\s+latest(?:\s+code)?\b", r"\bsync\s+(?:my\s+)?code\b"],
                "hi_roman": [r"\bgit\s+pull\s+karo\b", r"\blatest\s+code\s+lo\b"],
                "hi_deva": [r"गिट\s+पुल\s+करो", r"लेटेस्ट\s+कोड\s+लो"],
            },
            "slots": {},
            "run": _run_git_pull,
        },
        {
            "id": "dev_open_vscode",
            "description": "Open the project in VS Code.",
            "phrases": {
                "en": [r"\bopen\b.*\bvs\s*code\b", r"\bvs\s*code\b.*\bopen\b",
                       r"\bvscode\b", r"\blaunch\s+vs\s*code\b",
                       r"\bvisual\s+studio\s+code\b"],
                "hi_roman": [r"\bvs\s*code\s+mein\s+(project\s+)?kholo\b",
                             r"\bproject\s+vs\s*code\s+mein\s+kholo\b"],
                "hi_deva": [r"वीएस\s*कोड\s+में\s+खोलो", r"प्रोजेक्ट\s+वीएस\s*कोड\s+में\s+खोलो"],
            },
            "slots": {"path": {"question": "Which project folder?", "required": False}},
            "run": _run_open_vscode,
        },
        {
            "id": "dev_open_antigravity",
            "description": "Open the project in Antigravity.",
            "phrases": {
                "en": [r"\bantigravity\b", r"\bopen\b.*\bantigravity\b",
                       r"\blaunch\s+antigravity\b"],
                "hi_roman": [r"\bantigravity\s+mein\s+(project\s+)?kholo\b"],
                "hi_deva": [r"एंटीग्रैविटी\s+में\s+खोलो"],
            },
            "slots": {"path": {"question": "Which project folder?", "required": False}},
            "run": _run_open_antigravity,
        },
        {
            "id": "dev_run_project",
            "description": "Run the project dev server.",
            "phrases": {
                "en": [r"\brun\b.*\bproject\b", r"\bstart\b.*\bproject\b",
                       r"\bnpm\s+start\b", r"\brun\s+the\s+app\b", r"\bstart\s+dev\s+server\b"],
                "hi_roman": [r"\bproject\s+run\s+karo\b", r"\bapp\s+chalao\b"],
                "hi_deva": [r"प्रोजेक्ट\s+रन\s+करो", r"ऐप\s+चलाओ"],
            },
            "slots": {"path": {"question": "Which project folder?", "required": False}},
            "run": _run_run_project,
        },
        {
            "id": "dev_build_project",
            "description": "Build the project.",
            "phrases": {
                "en": [r"\bbuild\b.*\bproject\b", r"\bnpm\s+run\s+build\b",
                       r"\bcompile\b.*\bproject\b"],
                "hi_roman": [r"\bproject\s+build\s+karo\b"],
                "hi_deva": [r"प्रोजेक्ट\s+बिल्ड\s+करो"],
            },
            "slots": {"path": {"question": "Which project folder?", "required": False}},
            "run": _run_build_project,
        },
        {
            "id": "dev_test_project",
            "description": "Run project tests.",
            "phrases": {
                "en": [r"\brun\s+tests?\b", r"\btest\b.*\bproject\b", r"\bnpm\s+test\b",
                       r"\bpytest\b", r"\bproject\s+tests?\b"],
                "hi_roman": [r"\bproject\s+ka\s+test\s+karo\b", r"\btest\s+chalao\b"],
                "hi_deva": [r"प्रोजेक्ट\s+का\s+टेस्ट\s+करो", r"टेस्ट\s+चलाओ"],
            },
            "slots": {"path": {"question": "Which project folder?", "required": False}},
            "run": _run_test_project,
        },
        {
            "id": "dev_free_port",
            "description": "Free a TCP port by killing its process (netstat/taskkill).",
            "phrases": {
                "en": [r"\bfree\b.*\bport\b", r"\bkill\b.*\bport\b",
                       r"\brelease\s+port\b", r"\bport\s+\d+\s+.*\bfree\b"],
                "hi_roman": [r"\bport\s+\d+\s+(free|khaali)\s+karo\b"],
                "hi_deva": [r"पोर्ट\s+\d+\s+(फ्री|खाली)\s+करो"],
            },
            "slots": {"port": {"question": "Which port should I free?", "required": True}},
            "run": _run_free_port,
        },
        {
            "id": "dev_localhost_open",
            "description": "Open a localhost URL in the browser.",
            "phrases": {
                "en": [r"\bopen\s+localhost\b", r"\blocalhost\b", r"\blocal\s*host\b",
                       r"\blaunch\s+localhost\b"],
                "hi_roman": [r"\blocalhost\s+(kholo|open karo)\b"],
                "hi_deva": [r"लोकलहोस्ट\s+खोलो"],
            },
            "slots": {"port": {"question": "Which localhost port to open?", "required": False}},
            "run": _run_localhost_open,
        },
        {
            "id": "dev_json_pretty",
            "description": "Pretty-print JSON from the clipboard.",
            "phrases": {
                "en": [r"\bpretty\b.*\bjson\b", r"\bformat\b.*\bjson\b",
                       r"\bbeautify\s+json\b", r"\bjson\b.*\bformat\b"],
                "hi_roman": [r"\bjson\s+(format|pretty)\s+karo\b"],
                "hi_deva": [r"जेसन\s+फॉर्मेट\s+करो"],
            },
            "slots": {},
            "run": _run_json_pretty,
            "verify": _verify_json_pretty,
        },
        {
            "id": "dev_regex_test",
            "description": "Test a regex pattern against clipboard/sample text.",
            "phrases": {
                "en": [r"\btest\b.*\bregex\b", r"\bregex\b.*\btest\b",
                       r"\bcheck\b.*\bpattern\b", r"\bmatch\s+pattern\b"],
                "hi_roman": [r"\bregex\s+(test|check)\s+karo\b"],
                "hi_deva": [r"रेजेक्स\s+टेस्ट\s+करो"],
            },
            "slots": {
                "pattern": {"question": "What pattern should I test?", "required": True},
                "sample": {"question": "What text to test against? (blank = clipboard)", "required": False},
            },
            "run": _run_regex_test,
        },
        {
            "id": "dev_docker_list",
            "description": "List running docker containers.",
            "phrases": {
                "en": [r"\blist\b.*\bdocker\b", r"\bdocker\s+ps\b", r"\bdocker\s+list\b",
                       r"\bshow\b.*\bcontainers?\b(?![\s\w]*\blogs?\b)"],
                "hi_roman": [r"\bdocker\s+containers?\s+dikhao\b"],
                "hi_deva": [r"डॉकर\s+कंटेनर\s+दिखाओ"],
            },
            "slots": {},
            "run": _run_docker_list,
        },
        {
            "id": "dev_docker_stop",
            "description": "Stop a docker container.",
            "phrases": {
                "en": [r"\bdocker\s+stop\b", r"\bstop\b.*\bcontainer\b", r"\bstop\s+docker\b"],
                "hi_roman": [r"\bdocker\s+container\s+(roko|stop karo)\b"],
                "hi_deva": [r"डॉकर\s+कंटेनर\s+रोको"],
            },
            "slots": {"container": {"question": "Which container?", "required": True}},
            "run": _run_docker_stop,
        },
        {
            "id": "dev_docker_logs",
            "description": "Show tail of docker container logs.",
            "phrases": {
                "en": [r"\bdocker\s+logs?\b", r"\bcontainer\s+logs?\b", r"\bshow\b.*\blogs?\b"],
                "hi_roman": [r"\bdocker\s+logs?\s+dikhao\b"],
                "hi_deva": [r"डॉकर\s+लॉग\s+दिखाओ"],
            },
            "slots": {"container": {"question": "Which container logs?", "required": True}},
            "run": _run_docker_logs,
        },
        {
            "id": "dev_speedtest",
            "description": "Quick wifi speed test with spoken report.",
            "phrases": {
                "en": [r"\bspeed\s*test\b", r"\bwifi\s+speed\b", r"\binternet\s+speed\b",
                       r"\bnetwork\s+speed\b", r"\bcheck\b.*\bspeed\b"],
                "hi_roman": [r"\bwifi\s+speed\s+(check|test)\s+karo\b",
                             r"\binternet\s+speed\s+batao\b"],
                "hi_deva": [r"वाईफाई\s+स्पीड\s+(चेक|टेस्ट)\s+करो", r"इंटरनेट\s+स्पीड\s+बताओ"],
            },
            "slots": {},
            "run": _run_speedtest,
        },
    ]


def match_power(text: str) -> Optional[Dict[str, Any]]:
    """Return the first power whose trilingual regex matches text, else None."""
    t = str(text or "")
    if not t.strip():
        return None
    for power in get_powers():
        for lang in ("en", "hi_roman", "hi_deva"):
            for pat in power.get("phrases", {}).get(lang, []):
                try:
                    if re.search(pat, t, re.IGNORECASE):
                        return power
                except re.error:
                    continue
    return None


def match_power_id(text: str) -> Optional[str]:
    """Convenience: matched power id for a voice command, else None."""
    m = match_power(text)
    return m["id"] if m else None

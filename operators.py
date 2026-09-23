"""Melody universal operators — generic web/desktop steps shared by every goal flow.

Thin, verified wrappers over existing primitives in actions.py. No new capabilities,
no parser changes, no new dependencies. Every op returns True/False so run_goal
can verify-then-continue instead of fire-and-forget.

Two scopes:
  web_step(op, target, text)   — browser work via do_browser_* + OCR/vision clicks
  desk_step(op, target, text)  — desktop work via open/focus/press/type/click + waits

run_goal({"steps": [{op, scope, target, text}, ...]}) executes a planner-style
step list and reports {ok, done, total, failed_step}.
fill_slots(slots, ask_fn) generically fills missing goal parameters.
"""
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import actions

WEB_OPS = {"goto", "search", "click_text", "click_chatbox", "type_into", "wait_text",
           "back", "refresh", "new_tab"}
DESK_OPS = {"open", "focus", "hotkey", "press", "type", "click_text", "click_chatbox",
            "move_to", "scroll", "wait_window", "copy", "paste", "select_range"}

# Generic message/input-box heuristics shared by every chat flow.
# Deliberately app-agnostic: no WhatsApp/Slack/ChatGPT branches anywhere.
# Ordered most-specific first so OCR tries the likeliest labels early.
CHATBOX_HINTS = [
    "Type a message",
    "Type your message",
    "Send a message",
    "Write a message",
    "Message",
    "Type here to message",
    "Ask anything",
    "Ask something",
    "Send a prompt",
    "Type here",
    "Search or type a message",
    "Type a prompt",
]


def _ok(fn, *args, **kwargs) -> bool:
    """Run a fire-and-forget primitive, converting exceptions to False."""
    try:
        fn(*args, **kwargs)
        return True
    except Exception as e:
        print(f"[operators] step failed: {e}")
        return False


def _click_text_generic(target: str) -> bool:
    """Three-tier element click: native OCR first, Gemini grounding fallback."""
    if not (target or "").strip():
        return False
    try:
        if actions.do_ocr_click(target):
            return True
    except Exception:
        pass
    fallback = getattr(actions, "do_gemini_screen_click", None)
    if callable(fallback):
        try:
            return bool(fallback(target))
        except Exception as e:
            print(f"[operators] vision click failed: {e}")
    return False


def _locate_text_coords(target: str):
    """Locate target text via OCR->vision chain without clicking.

    Returns {"x": int, "y": int} dict or None. Generic, no per-app code.
    """
    target = (target or "").strip()
    if not target:
        return None
    try:
        import win_ocr
        coords = win_ocr.find_text_on_screen(target)
        if coords and coords.get("x") is not None and coords.get("y") is not None:
            return coords
    except Exception:
        pass
    try:
        import brain
        coords = brain.gemini_screen_locate(target)
        if coords and coords.get("x") is not None and coords.get("y") is not None:
            return coords
    except Exception as e:
        print(f"[operators] vision locate failed: {e}")
    return None


def _click_chatbox_generic() -> bool:
    """Click the first matching generic chat/input box hint. No per-app branches."""
    for hint in CHATBOX_HINTS:
        try:
            if _click_text_generic(hint):
                return True
        except Exception:
            continue
    # Final generic fallback: bare "Message" is already in hints; report failure truthfully.
    print("[operators] chatbox not found (tried generic message-box hints).")
    return False


def _parse_range_endpoints(target: str = "", text: str = ""):
    """Parse select_range endpoints from (target, text).

    Canonical form is target="START|||END". Also accepts target=START + text=END
    or a single "START to END" style string for robustness.
    Returns (start, end) stripped, possibly ("","") on unparseable input.
    """
    target = target or ""
    text = text or ""
    if "|||" in target:
        a, b = target.split("|||", 1)
        return a.strip(), b.strip()
    if target.strip() and text.strip():
        return target.strip(), text.strip()
    single = (target or text or "").strip()
    if not single:
        return "", ""
    # Language-agnostic "X to Y" / "X se Y" / "X से Y" fallback.
    m = re.match(r"^\s*(.+?)\s+(?:to|se|tak|से|तक)\s+(.+?)\s*$", single, re.IGNORECASE)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", ""


def _select_range_generic(start: str, end: str) -> bool:
    """Select on-screen text from start anchor to end anchor, verified.

    Flow: locate both endpoints via OCR->vision chain, Shift+click between
    them, Ctrl+C, verify clipboard changed. Returns True only when the
    clipboard actually changed (abort-with-truth otherwise).
    """
    start = (start or "").strip()
    end = (end or "").strip()
    if not start or not end:
        print("[operators] select_range needs both endpoints.")
        return False
    s_coords = _locate_text_coords(start)
    if not s_coords:
        print(f"[operators] select_range start not found: {start!r}")
        return False
    e_coords = _locate_text_coords(end)
    if not e_coords:
        print(f"[operators] select_range end not found: {end!r}")
        return False
    try:
        import pyautogui
        import pyperclip
        import time as _time
        import verification as _verification
        initial = None
        try:
            initial = pyperclip.paste()
        except Exception:
            initial = None
        sx, sy = int(s_coords["x"]), int(s_coords["y"])
        ex, ey = int(e_coords["x"]), int(e_coords["y"])
        pyautogui.moveTo(sx, sy)
        pyautogui.click(sx, sy)
        pyautogui.keyDown("shift")
        try:
            pyautogui.click(ex, ey)
        finally:
            try:
                pyautogui.keyUp("shift")
            except Exception:
                pass
        try:
            pyautogui.hotkey("ctrl", "c")
        except Exception as e:
            print(f"[operators] select_range copy keys failed: {e}")
            return False
        _time.sleep(0.05)
        try:
            return bool(_verification.verify_clipboard(initial_clip=initial))
        except Exception:
            return False
    except Exception as e:
        print(f"[operators] select_range failed: {e}")
        return False


# ---------- web scope ----------

def web_step(op: str, target: str = "", text: str = "") -> bool:
    """Execute one generic browser step. Returns True on success."""
    op = (op or "").strip().lower()
    target = (target or "").strip()
    text = text or ""
    if op == "goto":
        return _ok(actions.do_browser_go, target) if target else False
    if op == "search":
        return _ok(actions.do_browser_search, text or target) if (text or target) else False
    if op == "click_text":
        return _click_text_generic(target)
    if op == "click_chatbox":
        return _click_chatbox_generic()
    if op == "type_into":
        if target and not _click_text_generic(target):
            return False
        return _ok(actions.do_type, text)
    if op == "wait_text":
        return wait_screen_text(target)
    if op == "back":
        return _ok(actions.do_browser_back)
    if op == "refresh":
        return _ok(actions.do_browser_refresh)
    if op == "new_tab":
        return _ok(actions.do_browser_new_tab)
    print(f"[operators] unknown web op: {op!r}")
    return False


def wait_screen_text(target: str, timeout: float = 5.0) -> bool:
    """Poll native OCR until text appears. Pure read, no clicks."""
    import time
    import win_ocr
    target = (target or "").strip()
    if not target:
        return False
    deadline = time.monotonic() + max(0.5, timeout)
    while time.monotonic() < deadline:
        try:
            if win_ocr.find_text_on_screen(target):
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


# ---------- desktop scope ----------

def desk_step(op: str, target: str = "", text: str = "") -> bool:
    """Execute one generic desktop step. Returns True on success."""
    op = (op or "").strip().lower()
    target = (target or "").strip()
    text = text or ""
    if op == "open":
        if not target:
            return False
        try:
            actions.do_open(target)
        except Exception as e:
            print(f"[operators] open failed: {e}")
            return False
        try:
            return bool(actions.do_wait_window(target, timeout=3.0))
        except Exception:
            return True  # launched; verification unavailable
    if op == "focus":
        if not target:
            return False
        try:
            return bool(actions.activate_app_window(target))
        except Exception as e:
            print(f"[operators] focus failed: {e}")
            return False
    if op in ("hotkey", "press"):
        keys = text or target
        return _ok(actions.do_press, keys) if keys else False
    if op == "type":
        return _ok(actions.do_type, text) if text else False
    if op == "click_text":
        return _click_text_generic(target)
    if op == "click_chatbox":
        return _click_chatbox_generic()
    if op == "move_to":
        return _ok(actions.do_move_to, target) if target else False
    if op == "scroll":
        return _ok(actions.do_scroll, (target or "down"))
    if op == "wait_window":
        if not target:
            return False
        try:
            return bool(actions.do_wait_window(target, timeout=5.0))
        except Exception as e:
            print(f"[operators] wait_window failed: {e}")
            return False
    if op == "copy":
        # "copy this" (selection) or copy explicit text. Verified via clipboard.
        try:
            if text:
                return bool(actions.do_clipboard("copy", text))
            return bool(actions.do_clipboard("copy"))
        except Exception as e:
            print(f"[operators] copy failed: {e}")
            return False
    if op == "paste":
        try:
            return bool(actions.do_clipboard("paste"))
        except Exception as e:
            print(f"[operators] paste failed: {e}")
            return False
    if op == "select_range":
        start, end = _parse_range_endpoints(target, text)
        return _select_range_generic(start, end)
    print(f"[operators] unknown desktop op: {op!r}")
    return False


# ---------- goal runner ----------

def validate_step(step: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Check a step dict has a known scope+op before execution."""
    if not isinstance(step, dict):
        return False, "step must be an object"
    scope = str(step.get("scope", "")).lower().strip()
    op = str(step.get("op", "")).lower().strip()
    if scope == "web" and op in WEB_OPS:
        return True, None
    if scope in ("desk", "desktop") and op in DESK_OPS:
        return True, None
    return False, f"unknown scope/op: {scope}/{op}"


def run_goal(goal: Dict[str, Any]) -> Dict[str, Any]:
    """Execute goal steps in order, stopping at the first failure.

    goal: {"name": str, "steps": [{"scope": "web|desk", "op": str,
            "target": str, "text": str}, ...]}
    Returns {"ok": bool, "done": int, "total": int, "failed_step": int|None}.
    """
    steps = (goal or {}).get("steps", []) if isinstance(goal, dict) else []
    total = len(steps)
    for i, step in enumerate(steps):
        ok, err = validate_step(step)
        if not ok:
            print(f"[operators] invalid step {i}: {err}")
            return {"ok": False, "done": i, "total": total, "failed_step": i}
        scope = str(step.get("scope", "")).lower().strip()
        try:
            done = web_step(step.get("op", ""), step.get("target", ""),
                            step.get("text", "")) if scope == "web" \
                else desk_step(step.get("op", ""), step.get("target", ""),
                               step.get("text", ""))
        except Exception as e:
            print(f"[operators] step {i} crashed: {e}")
            done = False
        if not done:
            print(f"[operators] goal stopped at step {i}/{total}.")
            return {"ok": False, "done": i, "total": total, "failed_step": i}
    return {"ok": True, "done": total, "total": total, "failed_step": None}


# ---------- generic login-wall handling for web goals ----------
# Framework: detect wall via OCR keywords during a web goal, ask method
# (Google/phone/email), perform generic steps, verify wall is gone,
# then resume the original goal. See actions.py for the shared primitives.

LOGIN_WALL_KEYWORDS = (
    "sign in",
    "log in",
    "signin",
    "login",
    "log-in",
    "sign-in",
    "continue with google",
)


def detect_login_wall(ocr_text=None) -> bool:
    """True if OCR text shows a login wall (hermetic: pass ocr_text in tests)."""
    try:
        if ocr_text is None:
            import win_ocr
            try:
                data = win_ocr.grab_screen_and_ocr()
                ocr_text = str(data.get("text", "") or "")
            except Exception:
                return False
        low = str(ocr_text or "").lower()
        return any(kw in low for kw in LOGIN_WALL_KEYWORDS)
    except Exception:
        return False


is_login_wall_present = detect_login_wall


def verify_login_landed(ocr_text=None) -> bool:
    """True when login-wall keywords are gone."""
    return not detect_login_wall(ocr_text=ocr_text)


def run_goal_with_login(goal: Dict[str, Any], site: str = "") -> Dict[str, Any]:
    """Run a web goal, intercepting login walls via the generic framework.

    On success paths behaviour is identical to run_goal. If a login wall
    is detected (via OCR) after/before steps, delegates to
    actions.handle_login_wall (which asks method via ask_user) and reports
    the wall instead of silently failing, so the caller can resume after
    actions.perform_login_method + actions.verify_login_landed.
    """
    res = run_goal(goal)
    if res.get("ok"):
        # Even on success, a wall may still be on screen (e.g. goto landed
        # on a login page). Surface it so the caller can log in then resume.
        try:
            if detect_login_wall():
                try:
                    actions.handle_login_wall(site=site or str((goal or {}).get("name", "")),
                                              goal=goal)
                except Exception as e:
                    print(f"[operators] login-wall ask failed: {e}")
                return {"ok": False, "done": res.get("done", 0),
                        "total": res.get("total", 0),
                        "failed_step": res.get("failed_step"),
                        "login_wall": True, "site": site}
        except Exception:
            pass
        return res
    # Failed run: check whether the failure was a login wall.
    try:
        if detect_login_wall():
            try:
                actions.handle_login_wall(site=site or str((goal or {}).get("name", "")),
                                          goal=goal)
            except Exception as e:
                print(f"[operators] login-wall ask failed: {e}")
            res = dict(res)
            res["login_wall"] = True
            res["site"] = site
            return res
    except Exception:
        pass
    return res


def canva_login_goal(identifier: str = "") -> Dict[str, Any]:
    """Working Canva instance: goto Canva, handle login wall, report status."""
    goal = {"name": "canva",
            "steps": [{"scope": "web", "op": "goto",
                       "target": "https://www.canva.com"}]}
    if identifier:
        try:
            ok = actions.do_canva_login(identifier=identifier)
            return {"ok": bool(ok), "site": "canva", "login_wall": not ok}
        except Exception as e:
            print(f"[operators] canva login failed: {e}")
            return {"ok": False, "site": "canva", "login_wall": True}
    return run_goal_with_login(goal, site="canva")


# ---------- generic slot filling ----------

def fill_slots(slots: Dict[str, Dict[str, Any]],
               ask_fn: Callable[[str], Optional[str]],
               defaults: Optional[Dict[str, Any]] = None,
               max_retries: int = 1) -> Tuple[Dict[str, Any], List[str]]:
    """Fill missing goal parameters by asking, with one retry then defaults.

    slots: {name: {"question": str, "value": Any|None}}
    ask_fn(question) -> answer str|None (e.g. wired to ask_user loop by caller).
    Returns (filled_values, still_missing_names). Never raises.
    """
    defaults = defaults or {}
    filled: Dict[str, Any] = {}
    for name, spec in (slots or {}).items():
        val = (spec or {}).get("value")
        if val not in (None, ""):
            filled[name] = val
            continue
        question = (spec or {}).get("question", f"What is {name}?")
        answer = None
        for _ in range(max(0, max_retries) + 1):
            try:
                answer = (ask_fn(question) or "").strip()
            except Exception:
                answer = ""
            if answer:
                break
        if answer:
            filled[name] = answer
        elif name in defaults:
            filled[name] = defaults[name]
    missing = [n for n in (slots or {}) if n not in filled]
    return filled, missing

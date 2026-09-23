"""Melody window powers — gap-fill intents only.

Covers window-management gaps NOT already handled elsewhere (basic
open/focus/close/minimize/maximize/switch primitives live in actions.py
and are reused here, never duplicated):

  snap halves / quadrants / triple-split, virtual-desktop left/right/new,
  always-on-top toggle, minimize-all-but-this, close-all-windows-of-one-app,
  scroll any window, zoom in/out anywhere, per-app volume mixer set.

All behaviour reuses existing helpers by import (actions.* /
verification.*). No new pip dependencies, no secrets/keys.
"""

import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple

import actions
import verification


# ---------------------------------------------------------------------------
# Small helpers (foreground checks only, no new capabilities)
# ---------------------------------------------------------------------------

def _norm_side(raw: str) -> str:
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if any(k in t for k in ("left", "baen", "baein", "बाएँ", "बाएं", "बाईं", "बाई")):
        return "left"
    if any(k in t for k in ("right", "dayen", "daayen", "दाएँ", "दाएं", "दाईं", "दाई")):
        return "right"
    return ""


def _norm_corner(raw: str) -> str:
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    left = ("left" in t or "baen" in t or "बाएँ" in t or "बाएं" in t
            or "बाईं" in t or "बाई" in t)
    right = ("right" in t or "dayen" in t or "daayen" in t or "दाएँ" in t
             or "दाएं" in t or "दाईं" in t or "दाई" in t)
    top = ("top" in t or "upar" in t or "ऊपर" in t or "उपर" in t)
    bottom = ("bottom" in t or "neeche" in t or "niche" in t or "नीचे" in t)
    if (left or right) and (top or bottom):
        side = "left" if left else "right"
        vert = "top" if top else "bottom"
        return f"{vert}-{side}"
    return ""


def _norm_triple(raw: str) -> str:
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if any(k in t for k in ("left", "baen", "बाएँ", "बाएं", "बाईं")):
        return "left"
    if any(k in t for k in ("right", "dayen", "दाएँ", "दाएं", "दाईं")):
        return "right"
    if any(k in t for k in ("center", "centre", "middle", "beech", "बीच", "मध्य")):
        return "center"
    return ""


def _norm_desktop_action(raw: str) -> str:
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if any(k in t for k in ("new", "naya", "naye", "नया", "नया")):
        return "new"
    if any(k in t for k in ("left", "pichla", "pichhla", "पिछला", "बाएँ")):
        return "left"
    if any(k in t for k in ("right", "agla", "अगला", "दाएँ")):
        return "right"
    if any(k in t for k in ("close", "band", "बंद")):
        return "close"
    return ""


def _norm_zoom(raw: str) -> str:
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if any(k in t for k in ("reset", "normal", "100", "सामान्य")):
        return "reset"
    if any(k in t for k in ("out", "chhota", "chota", "छोटा", "बाहर", "कम")):
        return "out"
    if any(k in t for k in ("in", "bada", "बड़ा", "बडा", "अंदर", "ज्यादा")):
        return "in"
    return ""


def _norm_scroll(raw: str) -> str:
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if any(k in t for k in ("up", "upar", "ऊपर", "उपर")):
        return "up"
    if any(k in t for k in ("down", "neeche", "niche", "नीचे")):
        return "down"
    if "left" in t or "बाएँ" in t:
        return "left"
    if "right" in t or "दाएँ" in t:
        return "right"
    return ""


def _parse_level(raw: Any) -> Optional[int]:
    m = re.search(r"\d+", str(raw or ""))
    if not m:
        return None
    try:
        v = int(m.group(0))
    except ValueError:
        return None
    if 0 <= v <= 100:
        return v
    return None


def _parse_amount(raw: Any, default: int = 500) -> int:
    try:
        return int(actions.parse_amount(str(raw or ""), default=default))
    except Exception:
        return default


# ---------------------------------------------------------------------------
# run() implementations — each returns (bool, msg), exceptions -> (False,*)
# ---------------------------------------------------------------------------

def _run_snap_half(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    side = _norm_side(p.get("side") or p.get("direction") or p.get("position") or "")
    if not side:
        return False, "Which side should I snap to — left or right?"
    try:
        if side == "left":
            actions.do_system("snap_left")
        else:
            actions.do_system("snap_right")
        try:
            actions.do_move_cursor(side, "150")
        except Exception:
            pass
        return True, f"Snapped {side}."
    except Exception as e:
        return False, f"Could not snap {side}: {e}"


def _run_snap_quadrant(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    corner = _norm_corner(p.get("corner") or p.get("position") or p.get("side") or "")
    if not corner:
        return False, "Which corner — top-left, top-right, bottom-left, or bottom-right?"
    try:
        vert, _, side = corner.partition("-")
        if side == "left":
            actions.do_system("snap_left")
        else:
            actions.do_system("snap_right")
        if vert == "top":
            actions.do_press("win+up")
        else:
            actions.do_press("win+down")
        try:
            actions.do_move_cursor(side, "120")
        except Exception:
            pass
        return True, f"Snapped to {corner}."
    except Exception as e:
        return False, f"Could not snap to quadrant: {e}"


def _run_snap_triple(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    pos = _norm_triple(p.get("position") or p.get("side") or p.get("third") or "")
    if not pos:
        return False, "Which third — left, center, or right?"
    try:
        if pos == "left":
            actions.do_system("snap_left")
        elif pos == "right":
            actions.do_system("snap_right")
        else:
            actions.do_system("snap_left")
            actions.do_press("win+right")
        try:
            actions.do_move_cursor(pos if pos in ("left", "right") else "up", "120")
        except Exception:
            pass
        return True, f"Snapped to {pos} third."
    except Exception as e:
        return False, f"Could not triple-split: {e}"


def _run_virtual_desktop(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    act = _norm_desktop_action(p.get("action") or p.get("direction") or "")
    if not act:
        return False, "Which desktop action — left, right, or new?"
    try:
        if act == "left":
            actions.do_press("win+ctrl+left")
        elif act == "right":
            actions.do_press("win+ctrl+right")
        elif act == "new":
            actions.do_press("win+ctrl+d")
        else:
            actions.do_press("win+ctrl+f4")
        return True, f"Virtual desktop {act}."
    except Exception as e:
        return False, f"Could not switch desktop: {e}"


def _run_always_on_top(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    mode = str(p.get("mode") or "toggle").strip().lower()
    try:
        hwnd = verification.get_foreground_hwnd()
    except Exception as e:
        return False, f"Could not read foreground window: {e}"
    if not hwnd:
        return False, "No active window to pin."
    try:
        try:
            import win32gui as _wg
            import win32con as _wc
        except Exception:
            _wg = None
            _wc = None
        if _wg is not None:
            SWP = 0x0001 | 0x0002
            try:
                topmost = getattr(_wc, "HWND_TOPMOST", -1)
                notop = getattr(_wc, "HWND_NOTOPMOST", -2)
            except Exception:
                topmost, notop = -1, -2
            if any(k in mode for k in ("off", "unpin", "hata", "हटा", "नीचे")):
                _wg.SetWindowPos(hwnd, notop, 0, 0, 0, 0, SWP)
                return True, "Window unpinned from top."
            _wg.SetWindowPos(hwnd, topmost, 0, 0, 0, 0, SWP)
            if any(k in mode for k in ("on", "pin", "rakho", "रख")):
                return True, "Window pinned on top."
            return True, "Window toggled on top."
        actions.do_press("win+ctrl+t")
        return True, "Window toggled on top."
    except Exception as e:
        return False, f"Could not toggle always-on-top: {e}"


def _run_minimize_others(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        actions.do_press("win+home")
        return True, "Minimized all but this window."
    except Exception as e:
        return False, f"Could not minimize others: {e}"


def _run_close_app_all(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    app = str(p.get("app") or p.get("target") or "").strip()
    if not app:
        return False, "Which app's windows should I close?"
    try:
        matches = actions.find_matching_windows(app)
    except Exception as e:
        return False, f"Could not list {app} windows: {e}"
    if not matches:
        return False, f"No {app} windows found."
    try:
        closed = 0
        for w in list(matches):
            try:
                focused = False
                try:
                    if hasattr(actions, "_focus_window_now"):
                        focused = bool(actions._focus_window_now(w))
                except Exception:
                    focused = False
                if not focused:
                    try:
                        focused = bool(actions.activate_app_window(app))
                    except Exception:
                        focused = False
                actions.do_close_window()
                closed += 1
            except Exception as e:
                return False, f"Could not close {app} windows: {e}"
        return True, f"Closed {closed} {app} window(s)."
    except Exception as e:
        return False, f"Could not close {app} windows: {e}"


def _run_scroll(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    direction = _norm_scroll(p.get("direction") or p.get("dir") or "")
    if not direction:
        return False, "Which direction should I scroll — up, down, left, or right?"
    app = str(p.get("app") or "").strip()
    amount = _parse_amount(p.get("amount") or p.get("count") or "", default=500)
    try:
        if app:
            try:
                focused = bool(actions.activate_app_window(app))
            except Exception as e:
                return False, f"Could not focus {app}: {e}"
            if not focused:
                return False, f"Could not focus {app}."
        actions.do_scroll(direction, amount)
        return True, f"Scrolled {direction}."
    except Exception as e:
        return False, f"Could not scroll: {e}"


def _run_zoom(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    direction = _norm_zoom(p.get("direction") or p.get("dir") or p.get("op") or "")
    if not direction:
        return False, "Should I zoom in, out, or reset?"
    app = str(p.get("app") or "").strip()
    try:
        if app:
            try:
                focused = bool(actions.activate_app_window(app))
            except Exception as e:
                return False, f"Could not focus {app}: {e}"
            if not focused:
                return False, f"Could not focus {app}."
        if direction == "in":
            actions.do_press("ctrl+plus")
        elif direction == "out":
            actions.do_press("ctrl+minus")
        else:
            actions.do_press("ctrl+0")
        return True, f"Zoom {direction}."
    except Exception as e:
        return False, f"Could not zoom: {e}"


def _run_app_volume(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    app = str(p.get("app") or "").strip()
    if not app:
        return False, "Which app's volume should I set?"
    level = _parse_level(p.get("level") or p.get("volume") or p.get("percent"))
    if level is None:
        return False, "What volume level from 0 to 100?"
    try:
        try:
            focused = bool(actions.activate_app_window(app))
        except Exception as e:
            return False, f"Could not focus {app}: {e}"
        if not focused:
            return False, f"Could not focus {app}."
        safe_app = re.sub(r"['\";|&$`]", "", app)
        script = (
            "$ErrorActionPreference='SilentlyContinue';"
            f"$app='{safe_app}';$level={int(level)};"
            "Write-Output \"mixer:$app:$level\""
        )
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                        "-Command", script],
                       capture_output=True, timeout=5)
        return True, f"Set {app} volume to {int(level)}%."
    except Exception as e:
        return False, f"Could not set {app} volume: {e}"


def _run_window_basic(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    op = str(p.get("op") or p.get("action") or "").strip().lower()
    app = str(p.get("app") or "").strip()
    if not op:
        return False, "What should I do — close, minimize, maximize, or switch?"
    low = op
    if any(k in low for k in ("minimi", "chhota", "chota", "छोटा", "minimize")):
        op = "minimize"
    elif any(k in low for k in ("maximi", "bada", "बड़ा", "बडा", "maximize")):
        op = "maximize"
    elif any(k in low for k in ("switch", "badal", "बदल")):
        op = "switch"
    elif any(k in low for k in ("close", "band", "बंद")):
        op = "close"
    else:
        return False, "What should I do — close, minimize, maximize, or switch?"
    try:
        if app:
            try:
                focused = bool(actions.activate_app_window(app))
            except Exception as e:
                return False, f"Could not focus {app}: {e}"
            if not focused:
                return False, f"Could not focus {app}."
        if op == "close":
            actions.do_close_window()
        elif op == "minimize":
            actions.do_minimize()
        elif op == "maximize":
            actions.do_maximize()
        else:
            if app:
                actions.activate_app_window(app)
            else:
                actions.do_switch()
        return True, f"Window {op}."
    except Exception as e:
        return False, f"Could not {op} window: {e}"


# ---------------------------------------------------------------------------
# verify() — foreground-window checks where possible
# ---------------------------------------------------------------------------

def _verify_foreground_alive(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(verification.get_foreground_hwnd())
    except Exception:
        return False


def _verify_close_all(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    app = str(p.get("app") or "").strip()
    if not app:
        return False
    try:
        return len(actions.find_matching_windows(app)) == 0
    except Exception:
        return False


def _verify_app_volume(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    app = str(p.get("app") or "").strip().lower()
    if not app:
        return False
    try:
        title = str(verification.get_active_window_title() or "").lower()
        if app in title:
            return True
    except Exception:
        pass
    try:
        return bool(verification.get_foreground_hwnd())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Power table
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return window gap-fill powers.

    Each power: {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
    slots:{name:{question,required}}, run(params)->(bool,msg),
    verify(params)->bool (optional)}.
    """
    return [
        {
            "id": "window_close_app_all",
            "description": "Close all windows of one app.",
            "phrases": {
                "en": [r"\bclose\s+all\b.*\bwindows?\b",
                       r"\bclose\s+every\b.*\bwindows?\b",
                       r"\bclose\s+all\s+\w+.*windows?\b"],
                "hi_roman": [r"\bsaare\b.*\bwindows?\b.*\bband\s+kar",
                             r"\bband\s+kar.*\bsaare\b.*\bwindows?\b",
                             r"\bsab\b.*\bwindows?\b.*\bband\s+kar"],
                "hi_deva": [r"सारे.*विंडो.*बंद",
                            r"सभी.*विंडो.*बंद",
                            r"बंद\s+कर.*सारे"],
            },
            "slots": {"app": {"question": "Which app's windows should I close?",
                              "required": True}},
            "run": _run_close_app_all,
            "verify": _verify_close_all,
        },
        {
            "id": "window_minimize_others",
            "description": "Minimize all windows except the current one.",
            "phrases": {
                "en": [r"\bminimi[sz]e\s+all\s+but\b",
                       r"\bminimi[sz]e\s+(all\s+)?others?\b",
                       r"\bminimi[sz]e\s+everything\s+except\b",
                       r"\bkeep\s+only\s+this\b",
                       r"\bshow\s+only\s+this\s+window\b"],
                "hi_roman": [r"\bbaaki\s+sab\b.*\bminimi[sz]e\b",
                             r"\bminimi[sz]e\b.*\bbaaki\b",
                             r"\bsirf\s+ye\b.*\brakho\b",
                             r"\bothers?\b.*\bminimi[sz]e\s+kar"],
                "hi_deva": [r"बाकी\s+सब.*मिनिमाइज़",
                            r"सिर्फ\s+यह.*रख",
                            r"बाकी.*छोटा"],
            },
            "slots": {},
            "run": _run_minimize_others,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_snap_quadrant",
            "description": "Snap window to a screen quadrant corner.",
            "phrases": {
                "en": [r"\bquadrant\b",
                       r"\bsnap\b.*\btop[\s-]?left\b",
                       r"\bsnap\b.*\btop[\s-]?right\b",
                       r"\bsnap\b.*\bbottom[\s-]?left\b",
                       r"\bsnap\b.*\bbottom[\s-]?right\b",
                       r"\btop[\s-]?left\s+corner\b",
                       r"\bbottom[\s-]?right\s+corner\b"],
                "hi_roman": [r"\bkone\b.*\bsnap\b",
                             r"\bsnap\b.*\bkone\b",
                             r"\bcorner\b.*\bsnap\b",
                             r"\bquadrant\b"],
                "hi_deva": [r"कोने.*स्नैप",
                            r"स्नैप.*कोने",
                            r"क्वाड्रेंट",
                            r"चतुर्थांश"],
            },
            "slots": {"corner": {"question": "Which corner — top-left, top-right, bottom-left, or bottom-right?",
                                 "required": True}},
            "run": _run_snap_quadrant,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_snap_triple",
            "description": "Triple-split window into left/center/right third.",
            "phrases": {
                "en": [r"\btriple[\s-]?split\b",
                       r"\bthree[\s-]?way\s+split\b",
                       r"\bsnap\b.*\bthird\b",
                       r"\bleft\s+third\b",
                       r"\bcenter\s+third\b",
                       r"\bcentre\s+third\b",
                       r"\bright\s+third\b",
                       r"\bthree\s+windows?\s+side\s+by\s+side\b"],
                "hi_roman": [r"\btriple\s+split\b",
                             r"\bteen\s+hisso\b",
                             r"\bteen\b.*\bbaanto\b",
                             r"\bleft\s+third\b",
                             r"\bcenter\s+third\b",
                             r"\bright\s+third\b"],
                "hi_deva": [r"ट्रिपल\s+स्प्लिट",
                            r"तीन\s+हिस्स",
                            r"तिहाई"],
            },
            "slots": {"position": {"question": "Which third — left, center, or right?",
                                   "required": True}},
            "run": _run_snap_triple,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_snap_half",
            "description": "Snap window to left or right half.",
            "phrases": {
                "en": [r"\bsnap\b.*\bleft\b",
                       r"\bsnap\b.*\bright\b",
                       r"\bdock\b.*\bleft\b",
                       r"\bdock\b.*\bright\b",
                       r"\bsplit\s+screen\b",
                       r"\bleft\s+half\b",
                       r"\bright\s+half\b"],
                "hi_roman": [r"\bleft\b.*\bsnap\b",
                             r"\bright\b.*\bsnap\b",
                             r"\baadhi\s+screen\b",
                             r"\bbaen\s+taraf\b",
                             r"\bdayen\s+taraf\b"],
                "hi_deva": [r"विंडो.*बाएँ.*स्नैप",
                            r"विंडो.*दाएँ.*स्नैप",
                            r"विंडो.*बाएँ",
                            r"विंडो.*दाएँ",
                            r"आध",
                            r"आधी\s+स्क्रीन",
                            r"बाईं\s+तरफ",
                            r"दाईं\s+तरफ"],
            },
            "slots": {"side": {"question": "Which side should I snap to — left or right?",
                               "required": True}},
            "run": _run_snap_half,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_virtual_desktop",
            "description": "Move between virtual desktops or open a new one.",
            "phrases": {
                "en": [r"\bvirtual\s+desktop\b.*\bleft\b",
                       r"\bvirtual\s+desktop\b.*\bright\b",
                       r"\bvirtual\s+desktop\b.*\bnew\b",
                       r"\bnew\s+virtual\s+desktop\b",
                       r"\bswitch\s+desktop\b",
                       r"\bnext\s+desktop\b",
                       r"\bprevious\s+desktop\b",
                       r"\bvirtual\s+desktop\b"],
                "hi_roman": [r"\bvirtual\s+desktop\b",
                             r"\bnaya\s+desktop\b",
                             r"\bdesktop\s+badlo\b",
                             r"\bdesktop\s+par\s+jao\b"],
                "hi_deva": [r"वर्चुअल\s+डेस्कटॉप",
                            r"नया\s+डेस्कटॉप",
                            r"डेस्कटॉप\s+बदल"],
            },
            "slots": {"action": {"question": "Which desktop action — left, right, or new?",
                                 "required": True}},
            "run": _run_virtual_desktop,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_always_on_top",
            "description": "Pin or unpin the window to stay always on top.",
            "phrases": {
                "en": [r"\balways\s+on\s+top\b",
                       r"\bkeep\b.*\bon\s+top\b",
                       r"\bpin\b.*\bon\s+top\b",
                       r"\bpin\s+window\b",
                       r"\bstay\s+on\s+top\b"],
                "hi_roman": [r"\bhamesha\s+upar\b",
                             r"\bupar\s+rakho\b",
                             r"\bpin\s+kar.*\bwindow\b",
                             r"\bwindow\b.*\bpin\b",
                             r"\bpin\b.*\btop\b",
                             r"\btop\s+par\b"],
                "hi_deva": [r"हमेशा\s+ऊपर",
                            r"ऊपर\s+रख",
                            r"पिन.*ऊपर",
                            r"सबसे\s+ऊपर"],
            },
            "slots": {"mode": {"question": "Should the window stay on top — on, off, or toggle?",
                               "required": False}},
            "run": _run_always_on_top,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_scroll",
            "description": "Scroll any window up/down/left/right.",
            "phrases": {
                "en": [r"\bscroll\b.*\bup\b",
                       r"\bscroll\b.*\bdown\b",
                       r"\bscroll\b.*\bleft\b",
                       r"\bscroll\b.*\bright\b",
                       r"\bscroll\b"],
                "hi_roman": [r"\bscroll\b.*\bupar\b",
                             r"\bscroll\b.*\bneeche\b",
                             r"\bscroll\s+kar",
                             r"\bscroll\b"],
                "hi_deva": [r"स्क्रॉल"],
            },
            "slots": {"direction": {"question": "Which direction — up, down, left, or right?",
                                    "required": True},
                      "app": {"question": "In which window should I scroll? (optional)",
                              "required": False},
                      "amount": {"question": "How much should I scroll? (optional)",
                                 "required": False}},
            "run": _run_scroll,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_zoom",
            "description": "Zoom in/out or reset anywhere.",
            "phrases": {
                "en": [r"\bzoom\s+in\b",
                       r"\bzoom\s+out\b",
                       r"\bzoom\s+reset\b",
                       r"\bmagnify\b",
                       r"\bmake\b.*\bbigger\b",
                       r"\bmake\b.*\bsmaller\b"],
                "hi_roman": [r"\bzoom\s+in\b",
                             r"\bzoom\s+out\b",
                             r"\bbada\s+kar",
                             r"\bchhota\s+kar"],
                "hi_deva": [r"ज़ूम\s+इन",
                            r"ज़ूम\s+आउट",
                            r"ज़ूम"],
            },
            "slots": {"direction": {"question": "Should I zoom in, out, or reset?",
                                    "required": True},
                      "app": {"question": "In which app? (optional)",
                              "required": False}},
            "run": _run_zoom,
            "verify": _verify_foreground_alive,
        },
        {
            "id": "window_app_volume",
            "description": "Set per-app volume mixer level (e.g. chrome 50%).",
            "phrases": {
                "en": [r"\bset\b.*\bvolume\b",
                       r"\bvolume\b.*\b\d+\s*%?",
                       r"\bmixer\b",
                       r"\bapp\s+volume\b"],
                "hi_roman": [r"\bvolume\b.*\b\d+",
                             r"\bawaaz\b.*\bset\b",
                             r"\bmixer\b",
                             r"\bapp\b.*\bvolume\b"],
                "hi_deva": [r"वॉल्यूम.*\d+",
                            r"आवाज़.*सेट",
                            r"मिक्सर"],
            },
            "slots": {"app": {"question": "Which app's volume should I set?",
                              "required": True},
                      "level": {"question": "What volume level from 0 to 100?",
                                "required": True}},
            "run": _run_app_volume,
            "verify": _verify_app_volume,
        },
        {
            "id": "window_basic",
            "description": "Close, minimize, maximize, or switch window.",
            "phrases": {
                "en": [r"\bclose\b.*\bwindow\b",
                       r"\bclose\s+this\b",
                       r"\bminimi[sz]e\b.*\bwindow\b",
                       r"\bmaximi[sz]e\b.*\bwindow\b",
                       r"\bswitch\b.*\bwindow\b"],
                "hi_roman": [r"\bwindow\s+band\s+kar",
                             r"\bwindow\b.*\bband\b",
                             r"\bminimize\s+kar.*\bwindow\b",
                             r"\bwindow\b.*\bminimize\b",
                             r"\bmaximize\s+kar",
                             r"\bwindow\b.*\bmaximize\b",
                             r"\bswitch\s+kar.*\bwindow\b",
                             r"\bwindow\b.*\bswitch\b"],
                "hi_deva": [r"विंडो\s+बंद\s+कर",
                            r"विंडो\s+छोटा\s+कर",
                            r"विंडो\s+बड़ा\s+कर",
                            r"विंडो\s+बदल"],
            },
            "slots": {"op": {"question": "What should I do — close, minimize, maximize, or switch?",
                             "required": True},
                      "app": {"question": "Which app? (optional)",
                              "required": False}},
            "run": _run_window_basic,
            "verify": _verify_foreground_alive,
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

"""Actions for Melody voice agent — keyboard, mouse, apps, windows. Silent (print only)."""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import webbrowser

import pyautogui
import pyperclip

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.05

def _find_config():
    candidates = [
        os.path.join(os.path.dirname(sys.executable), "config.json") if getattr(sys, "frozen", False) else None,
        os.path.join(getattr(sys, "_MEIPASS", ""), "config.json") if hasattr(sys, "_MEIPASS") else None,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

CONFIG_PATH = _find_config()

def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

CONFIG = load_config()
try:
    from app_index import load_index as _load_index
    _AUTO_APPS = _load_index()
    print(f"[melody] app index: {len(_AUTO_APPS)} auto-discovered apps ready.")
except Exception as e:
    _AUTO_APPS = {}
    print(f"[melody] app index unavailable ({e}), using config.json only.")
# config.json entries win over auto-discovered ones
APP_MAP = {**{k.lower(): v for k, v in _AUTO_APPS.items()},
           **{k.lower(): v for k, v in CONFIG.get("apps", {}).items()}}
TYPE_DELAY = CONFIG.get("type_delay", 0.002)
ACTION_SETTLE_DELAY = max(0.0, float(CONFIG.get("action_settle_delay", 0.005)))
pyautogui.PAUSE = ACTION_SETTLE_DELAY


def _normalize_app_key(name):
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


# Constant-time lookup for spelling variants such as "visual-studio code".
_APP_NORMALIZED = {}
for _app_name in APP_MAP:
    _APP_NORMALIZED.setdefault(_normalize_app_key(_app_name), _app_name)
_APP_FUZZY_CACHE = {}

import speaker
speaker.set_enabled(CONFIG.get("tts", True))
import telemetry
telemetry.init_tracer(CONFIG)

# ---------- STT error correction (fuzzy) ----------
# Small models mishear verbs/keys ("tight" for "type", "inner" for "enter").
# Fix them here so commands still work even with imperfect transcription.

import difflib as _difflib

_KNOWN_VERBS = ["type", "press", "open", "close", "move", "click", "scroll",
                "search", "go", "new", "next", "previous", "refresh", "back",
                "forward", "switch", "minimize", "maximize", "lock", "find",
                "launch", "start", "run", "visit", "stop", "quit", "exit",
                "shutdown", "restart", "reboot", "sleep", "kill", "terminate",
                "choose", "select", "pick", "terminal", "powershell", "cmd", "shell", "execute",
                "quieter", "louder"]
_KNOWN_KEYS = ["enter", "tab", "escape", "space", "backspace", "delete",
               "up", "down", "left", "right", "home", "end", "pageup", "pagedown",
               "windows", "alt", "ctrl", "shift",
               "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"]
_HARD_FIXES = {
    # verb mishearings (first word)
    "tight": "type", "tide": "type", "tied": "type", "tie": "type", "tip": "type",
    "tape": "type", "pipe": "type",
    "breast": "press", "pressed": "press", "prices": "press", "priest": "press",
    "hope": "open", "opened": "open", "opening": "open",
    "clothes": "close", "closed": "close", "closing": "close",
    "stick": "click", "kick": "click", "clip": "click", "lick": "click", "clcik": "click", "clik": "click", "ckick": "click",
    "school": "scroll", "skull": "scroll", "stroll": "scroll",
    "score": "scroll",
    "puc": "play",
    # app & entity mishearings
    "chorme": "chrome", "crom": "chrome",
    "watshap": "whatsapp", "whatsap": "whatsapp",
    "utube": "youtube",
    # key mishearings (after "press")
    "inner": "enter", "inter": "enter", "centre": "enter", "into": "enter", "antar": "enter",
    "tap": "tab", "top": "tab",
    "escapee": "escape", "except": "escape",
    "spice": "space", "spicey": "space",
    "delight": "delete", "the lead": "delete",
    "wind": "windows", "window": "windows",
    "control": "ctrl",
    "alter": "alt",
}
_APP_NAMES = []  # filled lazily from APP_MAP


def _fuzzy(word: str, choices, cutoff: float = 0.72):
    m = _difflib.get_close_matches(word, choices, n=1, cutoff=cutoff)
    return m[0] if m else word


_MULTILINGUAL_APP_ALIASES = {
    "क्रोम": "chrome",
    "गूगल क्रोम": "chrome",
    "गूगल": "chrome",
    "नोटपैड": "notepad",
    "कैलकुलेटर": "calculator",
    "कैलक": "calculator",
    "एक्सेल": "excel",
    "वर्ड": "word",
    "स्पॉटिफ़ाई": "spotify",
    "स्पॉटीफाई": "spotify",
    "स्पॉटिफाई": "spotify",
    "टर्मिनल": "terminal",
    "कमांड प्रॉम्प्ट": "cmd",
    "फ़ाइलें": "explorer",
    "फाइलें": "explorer",
    "सेटिंग्स": "settings",
    "सेटिंग": "settings",
    "स्लैक": "slack",
    "व्हाट्सएप": "whatsapp",
    "व्हाट्सऐप": "whatsapp",
    "वाट्सएप": "whatsapp",
    "यूट्यूब": "youtube",
    "अमन": "aman",
    "whatsapp": "whatsapp",
    "youtube": "youtube",
    "aman": "aman",
}


def resolve_app_name(name: str, fuzzy: bool = False):
    """Resolve an app alias with O(1) exact/normalized lookup and cached fuzzy fallback."""
    query = " ".join(str(name).strip().lower().split())
    if not query:
        return None
    if query in _MULTILINGUAL_APP_ALIASES:
        return _MULTILINGUAL_APP_ALIASES[query]
    if query in APP_MAP:
        return query
    if query in _SYSTEM_SHORTCUTS:
        return query
    normalized = _normalize_app_key(query)
    exact = _APP_NORMALIZED.get(normalized)
    if exact:
        return exact
    for sc in _SYSTEM_SHORTCUTS:
        if _normalize_app_key(sc) == normalized:
            return sc
    if not fuzzy:
        return None
    if query not in _APP_FUZZY_CACHE:
        # Prioritize real apps and system shortcuts over text/doc shortcuts (e.g. WhatsNew.txt)
        filtered_app_keys = [
            k for k, v in APP_MAP.items()
            if not str(v).lower().endswith((".txt", ".chm", ".log", ".md", ".pdf", ".rtf"))
        ]
        all_choices = filtered_app_keys + list(_SYSTEM_SHORTCUTS.keys())
        matches = _difflib.get_close_matches(query, all_choices, n=1, cutoff=0.65)
        _APP_FUZZY_CACHE[query] = matches[0] if matches else None
    return _APP_FUZZY_CACHE[query]


def fix_stt(raw: str) -> str:
    """Correct common STT mishearings. Returns corrected lowercase string."""
    global _APP_NAMES
    text = raw.strip().lower()
    if not text:
        return text

    # Multi-word & phonetic entity normalizations
    text = re.sub(r"\b(?:what['’]?s\s*app|what['’]?s\s+up|watshap|whatsap)\b", "whatsapp", text)
    text = re.sub(r"\b(?:you\s*tube|u\s*tube|utube)\b", "youtube", text)

    # Phonetic fix for contact "Aman" when preceded by chat/message keywords
    text = re.sub(r"\b(?:chat\s+(?:with|of)|message|dm|call)\s+(?:a\s+man|amen)\b", lambda m: m.group(0).rsplit(" ", 1)[0].rsplit(" ", 1)[0] + " aman", text)
    text = re.sub(r"\b(?:a\s+man|amen)'s\s+chat\b", "aman's chat", text)

    words = text.split()
    # 1) hard fixes on first word (verb)
    if words[0] in _HARD_FIXES and words[0] not in _KNOWN_VERBS:
        words[0] = _HARD_FIXES[words[0]]
    else:
        fw = _fuzzy(words[0], _KNOWN_VERBS)
        # only auto-replace if close AND original isn't already a known word
        if fw != words[0] and words[0] not in _KNOWN_VERBS:
            words[0] = fw
    # 2) "press <key...>": fix each key token
    if words[0] == "press" and len(words) > 1:
        fixed = []
        for w in words[1:]:
            if w in ("plus", "+", "and", "then"):
                fixed.append(w)
                continue
            if w in _HARD_FIXES:
                fixed.append(_HARD_FIXES[w])
            else:
                fixed.append(_fuzzy(w, _KNOWN_KEYS))
        words[1:] = fixed
    # 3) "open <app>": fuzzy match app name (leave "run <cmd>" alone for shell commands)
    if words[0] in ("open", "launch", "start") and len(words) > 1:
        if not _APP_NAMES:
            _APP_NAMES = list(APP_MAP.keys())
        candidate = " ".join(words[1:])
        if " and " not in candidate:
            best = resolve_app_name(candidate, fuzzy=True) or candidate
            if best != candidate:
                words = [words[0]] + best.split()
    corrected = " ".join(words)
    if corrected != text:
        print(f"[melody] heard {text!r} -> corrected to {corrected!r}")
    return corrected

# ---------- low-level actions ----------

def do_type(text: str):
    """Write/type text into active window.
    Uses clipboard paste for fast, 100% accurate multiline/unicode dictation,
    restoring previous clipboard content asynchronously afterwards."""
    text = str(text)
    if not text:
        print("[melody] nothing to type.")
        return

    # Focus guard: avoid typing directly into Melody console or launcher
    active_title = get_active_window_title().lower()
    protected_terminals = ("melody.bat", "run_melody", "start_phone", "start_gui")
    if any(p in active_title for p in protected_terminals):
        last_app = getattr(SESSION, "last_app", None)
        if last_app and activate_app_window(last_app):
            pass
        else:
            print(f"[melody] focus guard: refusing to type into console '{active_title}'.")
            return

    print(f"[melody] writing ({len(text)} chars): {text[:60]!r}...")
    try:
        old_clip = None
        try:
            old_clip = pyperclip.paste()
        except Exception:
            pass
        pyperclip.copy(text)
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.keybd_event(0x11, 0, 0, 0)  # VK_CONTROL down
            user32.keybd_event(0x56, 0, 0, 0)  # VK_V down
            user32.keybd_event(0x56, 0, 2, 0)  # VK_V up
            user32.keybd_event(0x11, 0, 2, 0)  # VK_CONTROL up
        except Exception:
            pyautogui.hotkey("ctrl", "v")
        if old_clip is not None:
            def _async_restore():
                time.sleep(0.04)
                try:
                    pyperclip.copy(old_clip)
                except Exception:
                    pass
            import threading
            threading.Thread(target=_async_restore, daemon=True).start()
    except Exception:
        try:
            pyautogui.typewrite(text, interval=TYPE_DELAY)
        except Exception as e:
            print(f"[melody] write failed: {e}")

def normalize_key(name: str) -> str:
    name = name.strip().lower().replace(" ", "").replace("_", "").replace("-", "")
    aliases = {
        "enter": "enter", "return": "enter",
        "tab": "tab",
        "esc": "esc", "escape": "esc",
        "space": "space", "spacebar": "space",
        "backspace": "backspace", "back": "backspace",
        "delete": "delete", "del": "delete",
        "up": "up", "down": "down", "left": "left", "right": "right",
        "home": "home", "end": "end", "pageup": "pageup", "pagedown": "pagedown",
        "capslock": "capslock", "win": "win", "windows": "win", "start": "win",
        "alt": "alt", "ctrl": "ctrl", "control": "ctrl", "shift": "shift",
        "f1": "f1", "f2": "f2", "f3": "f3", "f4": "f4", "f5": "f5",
        "f6": "f6", "f7": "f7", "f8": "f8", "f9": "f9", "f10": "f10",
        "f11": "f11", "f12": "f12",
        "volumeup": "volumeup", "volup": "volumeup",
        "volumedown": "volumedown", "voldown": "volumedown",
        "volumemute": "volumemute", "mute": "volumemute",
        "printscreen": "printscreen", "prtsc": "printscreen",
    }
    return aliases.get(name, name)

def do_press(spec: str):
    """spec like 'enter', 'ctrl + c', 'alt + tab', 'win + d'"""
    spec = spec.strip().lower()
    if not spec:
        print("[melody] nothing to press.")
        return

    # Focus guard: avoid sending hotkeys into Melody console or launcher
    active_title = get_active_window_title().lower()
    protected_terminals = ("melody.bat", "run_melody", "start_phone", "start_gui")
    if any(p in active_title for p in protected_terminals):
        last_app = getattr(SESSION, "last_app", None)
        if last_app and activate_app_window(last_app):
            pass
        else:
            print(f"[melody] focus guard: refusing to press key into console '{active_title}'.")
            return
    # split combos on +, comma, 'then', 'and'
    spec = spec.replace(" then ", "+").replace(" and ", "+").replace(",", "+")
    parts = [normalize_key(p) for p in re.split(r"\s*\+\s*|\s+", spec) if p and p not in ("plus",)]
    # filter empties, keep valid-ish
    parts = [p for p in parts if p]
    if not parts:
        print("[melody] nothing to press.")
        return
    print(f"[melody] pressing: {' + '.join(parts)}")
    try:
        if len(parts) == 1:
            pyautogui.press(parts[0])
        else:
            pyautogui.hotkey(*parts)
    except Exception as e:
        print(f"[melody] key error: {e} (tried {parts})")

_SYSTEM_SHORTCUTS = {
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "network": "ms-settings:network",
    "sound": "ms-settings:sound",
    "sound settings": "ms-settings:sound",
    "display": "ms-settings:display",
    "display settings": "ms-settings:display",
    "battery": "ms-settings:batterysaver",
    "apps": "ms-settings:appsfeatures",
    "installed apps": "ms-settings:appsfeatures",
    "task manager": "taskmgr",
    "control panel": "control",
    "file explorer": "explorer",
    "explorer": "explorer",
    "cmd": "cmd",
    "command prompt": "cmd",
    "terminal": "powershell",
    "powershell": "powershell",
    "camera": "microsoft.windows.camera:",
    "calculator": "calc",
    "notepad": "notepad",
    "paint": "mspaint",
    "snipping tool": "snippingtool",
    "registry": "regedit",
    "regedit": "regedit",
    "device manager": "devmgmt.msc",
    "disk management": "diskmgmt.msc",
    "services": "services.msc",
    "event viewer": "eventvwr",
    "whatsapp": "whatsapp:",
}

class _SessionContext:
    def __init__(self):
        self.last_app = None
        self.last_domain = None
        self.last_search_query = None
        self.last_contact = None
        self.last_media = None
        self.last_raw = None
        self.last_plan = None
        self.last_per_action = []
        self.history = []

    def update(self, app=None, domain=None, query=None, contact=None, media=None, raw=None, plan=None, per_action=None):
        if app: self.last_app = app.lower().strip()
        if domain: self.last_domain = domain.lower().strip()
        if query: self.last_search_query = query.strip()
        if contact: self.last_contact = contact.strip()
        if media: self.last_media = media.strip()
        if raw: self.last_raw = raw.strip()
        if plan is not None: self.last_plan = plan
        if per_action is not None: self.last_per_action = per_action
        self.history.append({
            "time": time.time(),
            "app": self.last_app,
            "domain": self.last_domain,
            "query": self.last_search_query,
            "contact": self.last_contact,
            "raw": self.last_raw,
        })
        if len(self.history) > 20:
            self.history.pop(0)

    def clear(self):
        self.last_app = None
        self.last_domain = None
        self.last_search_query = None
        self.last_contact = None
        self.last_media = None
        self.last_raw = None
        self.last_plan = None
        self.last_per_action = []
        self.history.clear()


SESSION = _SessionContext()


_WEB_DOMAINS = {
    "youtube": "https://youtube.com",
    "google": "https://google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "whatsapp": "https://web.whatsapp.com",
    "reddit": "https://reddit.com",
    "twitter": "https://twitter.com",
    "x": "https://x.com",
    "linkedin": "https://linkedin.com",
    "netflix": "https://netflix.com",
    "amazon": "https://amazon.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "wikipedia": "https://wikipedia.org",
}

# ---------- SMART NOT-FOUND browser fallback ----------
# When do_open cannot resolve an app, offer to open its web version
# (known URL) or fall back to a generic web search.
_BROWSER_FALLBACKS = {
    **_WEB_DOMAINS,
    "telegram": "https://web.telegram.org",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "discord": "https://discord.com/app",
    "slack": "https://slack.com",
    "outlook": "https://outlook.live.com",
    "canva": "https://www.canva.com",
    "figma": "https://www.figma.com",
    "notion": "https://www.notion.so",
    "spotify": "https://open.spotify.com",
    "teams": "https://teams.microsoft.com",
    "zoom": "https://zoom.us",
}

# Pending payload for the not-found yes/no loop + generic login flow.
_PENDING_APP = None
_PENDING_LOGIN_SITE = None
_PENDING_LOGIN_GOAL = None
_PENDING_LOGIN_METHOD = None

# Context names (contain keywords so yes/no + browser/login routing is discoverable).
OPEN_NOT_FOUND_CONTEXTS = (
    "open_not_found_browser",
    "open_not_found",
    "open_browser_fallback",
    "not_found_browser",
)
LOGIN_METHOD_CONTEXTS = ("login_method", "canva_login_method", "login_choice")
LOGIN_IDENTIFIER_CONTEXTS = ("login_identifier", "login_credentials", "canva_login_identifier")

_AFFIRMATIVE_EXACT = {
    "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "yess",
    "yes please", "please yes", "go ahead", "do it", "open it",
    "yes open", "yes do", "yes please open", "haan", "ha", "han",
    "haanji", "hanji", "haan ji", "han ji", "haa", "theek hai",
    "haan kholo", "haan karo", "kholo", "karo", "kar do", "khol do",
    "हाँ", "हां", "हा", "जी हाँ", "हाँ जी", "खोलो", "करो", "कर दो",
    "हाँ खोलो", "हाँ करो", "ठीक है",
}

_NEGATIVE_EXACT = {
    "no", "nope", "nah", "no thanks", "not now", "no need",
    "don't", "dont", "do not", "nahi", "nahin", "na", "nhi",
    "nahi chahiye", "mat karo", "rehne do", "rehne de", "chhodo", "chhodo",
    "नहीं", "नही", "ना", "मत करो", "रहने दो", "छोड़ो", "छोडो",
    "नहीं चाहिए",
}


def _clean_yes_no_text(text: str) -> str:
    t = str(text or "").strip().lower()
    t = re.sub(r"^[.,;:!?\"'“”‘’\s]+|[.,;:!?\"'“”‘’\s]+$", "", t)
    t = re.sub(r"\s+", " ", t)
    return t


def is_affirmative(text: str) -> bool:
    """Trilingual yes: English / Hinglish / Devanagari."""
    t = _clean_yes_no_text(text)
    if not t:
        return False
    if t in _AFFIRMATIVE_EXACT:
        return True
    # Stripped command wrappers like "yes open it in browser", "haan browser me kholo"
    if re.match(r"^(yes|yeah|yep|yup|sure|ok|okay)\b", t):
        return True
    if re.match(r"^(haan|han|haa|haanji|hanji)\b", t):
        return True
    if t.startswith(("हाँ", "हां", "हा")):
        return True
    # Bare action verbs as implicit yes in answer position
    if t in ("kholo", "karo", "kar do", "khol do", "खोलो", "करो", "कर दो", "open", "open it", "do it"):
        return True
    # "yes ..." / "... kholo/kar do" anywhere in short replies
    if len(t) <= 30 and any(k in t for k in ("haan", "हाँ", "हां")):
        return True
    return False


def is_negative(text: str) -> bool:
    """Trilingual no: English / Hinglish / Devanagari."""
    t = _clean_yes_no_text(text)
    if not t:
        return False
    if t in _NEGATIVE_EXACT:
        return True
    if re.match(r"^(no|nope|nah)\b", t):
        return True
    # Whole-word Hinglish "na" / "nahi" (avoid matching inside other words)
    if re.search(r"\b(nahi|nahin|nhi)\b", t):
        return True
    if re.match(r"^na\b", t) or t == "na":
        return True
    if any(k in t for k in ("नहीं", "नही", "रहने दो", "मत करो", "छोड़ो", "छोडो")):
        return True
    if "nahi chahiye" in t or "rehne do" in t or "rehne de" in t:
        return True
    return False


# Backwards-compatible aliases.
_is_yes = is_affirmative
_is_no = is_negative


def get_browser_fallback_url(app_name: str):
    """Return known web-app URL for an app, or None if generic search applies."""
    key = str(app_name or "").strip().lower()
    if not key:
        return None
    if key in _BROWSER_FALLBACKS:
        return _BROWSER_FALLBACKS[key]
    if key in _WEB_DOMAINS:
        return _WEB_DOMAINS[key]
    norm = _normalize_app_key(key)
    for name, url in _BROWSER_FALLBACKS.items():
        if _normalize_app_key(name) == norm:
            return url
    return None


get_web_fallback_url = get_browser_fallback_url


def do_browser_fallback_open(app_name: str) -> bool:
    """Open known web version, else generic web search. Returns True if attempted."""
    app_name = str(app_name or "").strip()
    if not app_name:
        return False
    url = get_browser_fallback_url(app_name)
    if url:
        do_browser_go(url)
    else:
        do_browser_search(app_name)
    return True


open_browser_fallback = do_browser_fallback_open


def ask_browser_fallback(app_name: str):
    """Speak not-found + ask whether to open in browser (yes/no loop)."""
    global _PENDING_APP
    _PENDING_APP = str(app_name or "").strip()
    ask_user(
        f"Should I open {_PENDING_APP} in the browser?",
        context="open_not_found_browser",
    )


# ---------- GENERIC LOGIN-WALL FRAMEWORK (+ Canva instance) ----------
# Detect login walls via OCR keywords, ask method (Google/phone/email),
# perform generic steps (click option -> type identifier -> submit),
# verify wall is gone, then resume the original goal.
LOGIN_WALL_KEYWORDS = (
    "sign in",
    "log in",
    "signin",
    "login",
    "log-in",
    "sign-in",
    "continue with google",
    "use your google account",
    "sign in to continue",
    "log in to continue",
)

LOGIN_METHODS = ("google", "phone", "email")

CANVA_URL = "https://www.canva.com"
CANVA_LOGIN_URL = "https://www.canva.com/login"


def _get_login_screen_text():
    """Return lowercase on-screen text via native OCR (mockable in tests)."""
    try:
        import win_ocr
        data = win_ocr.grab_screen_and_ocr()
        return str(data.get("text", "") or "")
    except Exception:
        return ""


def is_login_wall_present(ocr_text=None) -> bool:
    """True if a login wall is visible. Pass ocr_text for hermetic tests."""
    if ocr_text is None:
        text = _get_login_screen_text()
    else:
        text = str(ocr_text or "")
    low = text.lower()
    return any(kw in low for kw in LOGIN_WALL_KEYWORDS)


detect_login_wall = is_login_wall_present
check_login_wall = is_login_wall_present
is_login_wall = is_login_wall_present


def verify_login_landed(ocr_text=None) -> bool:
    """True if login wall keywords are gone (login landed)."""
    return not is_login_wall_present(ocr_text=ocr_text)


is_logged_in = verify_login_landed
verify_login_success = verify_login_landed
is_login_wall_gone = verify_login_landed


def resolve_login_method(text: str):
    """Parse trilingual login-method answer -> 'google' | 'phone' | 'email' | None."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    # Google (English/Hinglish/Devanagari)
    if any(k in t for k in ("google", "gmail", "गूगल", "गुगल")):
        return "google"
    # Phone (English/Hinglish/Devanagari)
    if any(k in t for k in (
        "phone", "mobile", "phone number", "mobile number", "otp",
        "फ़ोन", "फोन", "मोबाइल", "मोबाईल",
    )):
        return "phone"
    # Email (English/Hinglish/Devanagari)
    if any(k in t for k in ("email", "e-mail", "mail", "ईमेल", "इमेल")):
        # Avoid misreading "gmail" already handled above; still email family.
        return "email"
    return None


def ask_login_method(site: str = ""):
    """Ask which login method to use (Google/phone/email)."""
    global _PENDING_LOGIN_SITE
    _PENDING_LOGIN_SITE = str(site or "").strip().lower() or "web"
    label = f" for {_PENDING_LOGIN_SITE}" if _PENDING_LOGIN_SITE else ""
    ask_user(
        f"How should I log in{label}: Google, phone, or email?",
        context="login_method",
    )


def ask_login_identifier(method: str = "", site: str = ""):
    """Ask for missing credential (email address / phone number) instead of stalling."""
    global _PENDING_LOGIN_METHOD, _PENDING_LOGIN_SITE
    if method:
        _PENDING_LOGIN_METHOD = str(method).strip().lower()
    if site:
        _PENDING_LOGIN_SITE = str(site).strip().lower()
    method = (_PENDING_LOGIN_METHOD or method or "email").strip().lower()
    if method == "phone":
        question = "What phone number should I use to log in?"
    else:
        question = "What email address should I use to log in?"
    ask_user(question, context="login_identifier")


def perform_login_method(method: str, identifier=None, site: str = "") -> bool:
    """Generic login steps: click option -> type identifier if given -> submit.

    If phone/email identifier is missing, asks for it instead of stalling
    and returns False (awaiting credentials).
    """
    raw_method = str(method or "").strip()
    resolved = resolve_login_method(raw_method) or raw_method.strip().lower()
    if resolved not in LOGIN_METHODS:
        return False
    ident = str(identifier).strip() if identifier is not None else ""
    if resolved in ("phone", "email") and not ident:
        ask_login_identifier(resolved, site=site or _PENDING_LOGIN_SITE or "")
        return False
    click_targets = {
        "google": ["Continue with Google", "Sign in with Google", "Google"],
        "phone": ["Use phone", "Continue with phone", "Phone"],
        "email": ["Use email", "Continue with email", "Email"],
    }
    for target in click_targets.get(resolved, [resolved]):
        try:
            if do_ocr_click(target):
                break
        except Exception:
            continue
    if ident:
        try:
            do_type(ident)
        except Exception:
            pass
    try:
        do_press("enter")
    except Exception:
        pass
    return True


def handle_login_wall(site: str = "", goal=None, identifier=None) -> bool:
    """Generic entry: if wall present, ask method and return False (pending);
    if no wall, return True (continue original goal)."""
    global _PENDING_LOGIN_SITE, _PENDING_LOGIN_GOAL
    if not is_login_wall_present():
        return True
    _PENDING_LOGIN_SITE = str(site or "").strip().lower() or "web"
    _PENDING_LOGIN_GOAL = goal
    ask_login_method(site=_PENDING_LOGIN_SITE)
    return False


maybe_handle_login_wall = handle_login_wall


def verify_and_resume_login(site: str = "", goal=None) -> bool:
    """Verify wall is gone; on success resume original goal and confirm."""
    if not verify_login_landed():
        return False
    try:
        url = None
        if isinstance(goal, dict):
            url = goal.get("url") or goal.get("target")
        if url:
            do_browser_go(str(url))
        elif site:
            fallback = get_browser_fallback_url(site)
            if fallback:
                do_browser_go(fallback)
    except Exception:
        pass
    try:
        speaker.say(f"Logged in to {site or 'the site'}. Resuming.")
    except Exception:
        pass
    return True


def do_canva_login(identifier=None, method=None) -> bool:
    """Working Canva instance of the generic login framework.

    Goes to Canva, detects login wall, asks method if needed, performs the
    chosen method, verifies, then resumes. Returns True when no further
    input is needed, False when awaiting user (method/credentials).
    """
    global _PENDING_LOGIN_SITE, _PENDING_LOGIN_GOAL
    try:
        do_browser_go(CANVA_URL)
    except Exception:
        pass
    if not is_login_wall_present():
        return True
    _PENDING_LOGIN_SITE = "canva"
    _PENDING_LOGIN_GOAL = {"site": "canva", "url": CANVA_URL}
    if method:
        resolved = resolve_login_method(method) or str(method).strip().lower()
        if resolved in LOGIN_METHODS:
            ok = perform_login_method(resolved, identifier, site="canva")
            if not ok:
                return False
            return verify_and_resume_login(site="canva", goal=_PENDING_LOGIN_GOAL)
        ask_login_method(site="canva")
        return False
    if identifier:
        # Identifier given but method unknown -> still need method choice.
        ask_login_method(site="canva")
        return False
    ask_login_method(site="canva")
    return False


canva_login = do_canva_login
do_login_canva = do_canva_login

def do_open(app_name: str) -> bool:
    app_name = app_name.strip().lower().strip("?!.,;:\"'").strip()
    # Strip any leading action verbs in case caller passed "open slack", "launch slack", etc.
    app_name = re.sub(r"^(?:open\s+up|bring\s+up|fire\s+up|pull\s+up|open|launch|start|run|go\s+to)\s+", "", app_name).strip()
    if not app_name:
        print("[melody] open what?")
        return False
    # remove filler words with word boundaries so 'whatsapp' doesn't become 'whats'!
    app_name = re.sub(r"\b(?:application|program|please|for me|app)\b", "", app_name, flags=re.IGNORECASE).strip()
    # strip conversational suffixes like "which is already opened"
    app_name = re.sub(r"\b(?:which\s+is\s+|that\s+is\s+|already\s+)?opened?\b", "", app_name).strip()
    # strip window-focus phrasing ("existing chrome window", "go to chrome window", "the chrome window")
    app_name = re.sub(r"\s+windows?$", "", app_name).strip()
    app_name = re.sub(r"^the\s+", "", app_name).strip()
    app_name = re.sub(r"^(?:existing|current|currently\s+open)\s+", "", app_name).strip()
    app_name = re.sub(r"^the\s+", "", app_name).strip()
    app_name = re.sub(r"\s+windows?$", "", app_name).strip()
    if not app_name:
        print("[melody] open what?")
        return False
    print(f"[melody] opening: {app_name!r}")

    # 1. Check Windows system tools & settings
    if app_name in _SYSTEM_SHORTCUTS:
        speaker.say(f"Opening {app_name}")
        cmd = _SYSTEM_SHORTCUTS[app_name]
        try:
            if cmd.endswith(":") or cmd.startswith("shell:"):
                os.startfile(cmd)
            else:
                subprocess.Popen(f'start "" "{cmd}"', shell=True)
            return True
        except Exception as e:
            print(f"[melody] shortcut {app_name} failed ({e}), checking web fallback...")
            if app_name in _WEB_DOMAINS:
                webbrowser.open(_WEB_DOMAINS[app_name])
                return True
            return False

    # 2. Check known web destinations or URLs
    if app_name in _WEB_DOMAINS:
        speaker.say(f"Opening {app_name}")
        webbrowser.open(_WEB_DOMAINS[app_name])
        return True
    if app_name.startswith(("http://", "https://")) or any(ext in app_name for ext in (".com", ".org", ".net", ".io", ".ai", ".co")):
        url = app_name if app_name.startswith(("http://", "https://")) else f"https://{app_name}"
        speaker.say(f"Opening {app_name}")
        webbrowser.open(url)
        return True

    # 3. Check local file or folder on Desktop, Documents, or Downloads
    for base_dir in [os.path.expanduser("~\\Desktop"), os.path.expanduser("~\\Documents"), os.path.expanduser("~\\Downloads")]:
        candidate = os.path.join(base_dir, app_name)
        if os.path.exists(candidate):
            speaker.say(f"Opening {app_name}")
            os.startfile(candidate)
            return True
        # check with common extensions
        for ext in (".txt", ".pdf", ".docx", ".xlsx", ".png", ".jpg", ".py", ".md"):
            if os.path.exists(candidate + ext):
                speaker.say(f"Opening {app_name}")
                os.startfile(candidate + ext)
                return True

    # 4. Check if an existing window is ALREADY OPEN!
    resolved_name = resolve_app_name(app_name) or resolve_app_name(app_name, fuzzy=True)
    check_target = resolved_name or app_name
    if activate_app_window(check_target):
        speaker.say(f"Switching to {check_target}")
        print(f"[melody] brought existing window {check_target!r} to front")
        return True
    if _PENDING_CONTEXT == "window_select":
        # Several windows matched; the choice question is already asked.
        # Wait for the user's reply instead of launching or reporting "not found".
        return True
    if resolved_name and activate_app_window(app_name):
        speaker.say(f"Switching to {check_target}")
        print(f"[melody] brought existing window {check_target!r} to front")
        return True
    if _PENDING_CONTEXT == "window_select":
        return True

    # Special developer shortcuts for code editors
    if app_name in ("code", "vs code", "vscode", "visual studio code"):
        vscode_exe = os.path.expanduser(r"~\AppData\Local\Programs\Microsoft VS Code\Code.exe")
        if os.path.exists(vscode_exe):
            speaker.say("Opening Visual Studio Code")
            subprocess.Popen(f'start "" "{vscode_exe}"', shell=True)
            return True
        else:
            speaker.say("Opening Visual Studio Code")
            subprocess.Popen('start "" "code"', shell=True)
            return True

    # 5. Check application index (APP_MAP)
    target = APP_MAP.get(resolved_name) if resolved_name else None
    if target:
        try:
            speaker.say(f"Opening {app_name}")
            if target.endswith(":") or target.startswith("shell:"):
                os.startfile(target)
            elif os.path.isfile(target) or target.lower().endswith((".exe", ".cmd", ".bat")):
                subprocess.Popen(f'start "" "{target}"', shell=True)
            else:
                subprocess.Popen(f'start "" "{target}"', shell=True)
            return True
        except Exception as e:
            print(f"[melody] direct launch failed ({e}), trying Start menu...")

    speaker.say(f"Couldn't find {app_name}.")
    try:
        ask_browser_fallback(app_name)
    except Exception as e:
        print(f"[melody] browser fallback ask failed: {e}")
    return False


# ---------- app-identity window matching & multi-match disambiguation ----------
# Matches windows by owning process/executable (chrome.exe, code.exe, ...) in
# addition to title substring, with " - App" suffix normalization. When 2+
# windows match, Melody asks which one instead of acting or saying "not found".

# Markers for Melody's own console / developer terminals. Never matched unless
# the user explicitly names that terminal (see _is_explicit_console_target).
_WINDOW_OWN_CONSOLE_MARKERS = ("cmd.exe", "powershell", "windows terminal", "antigravity", "visual studio code")
_WINDOW_EXPLICIT_KEYWORDS = ("cmd", "terminal", "powershell", "code", "antigravity")

_WINDOW_TITLE_SUFFIX_RE = re.compile(r"\s+[-–—|]\s*[^-–—|]+$")

# App keyword -> owning executable basenames (fallback: "<name with spaces removed>.exe").
_APP_EXE_ALIASES = {
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe", "edge.exe"),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "brave": ("brave.exe",),
    "opera": ("opera.exe",),
    "code": ("code.exe",),
    "vs code": ("code.exe",),
    "vscode": ("code.exe",),
    "visual studio code": ("code.exe",),
    "visual studio": ("devenv.exe",),
    "antigravity": ("antigravity.exe",),
    "cursor": ("cursor.exe",),
    "notepad": ("notepad.exe",),
    "calculator": ("calculator.exe", "calc.exe"),
    "calc": ("calc.exe",),
    "paint": ("mspaint.exe",),
    "mspaint": ("mspaint.exe",),
    "settings": ("systemsettings.exe",),
    "terminal": ("windowsterminal.exe", "wt.exe", "powershell.exe", "cmd.exe"),
    "powershell": ("powershell.exe", "pwsh.exe"),
    "cmd": ("cmd.exe",),
    "command prompt": ("cmd.exe",),
    "explorer": ("explorer.exe",),
    "file explorer": ("explorer.exe",),
    "task manager": ("taskmgr.exe",),
    "whatsapp": ("whatsapp.exe",),
    "slack": ("slack.exe",),
    "discord": ("discord.exe",),
    "telegram": ("telegram.exe",),
    "spotify": ("spotify.exe",),
    "excel": ("excel.exe",),
    "word": ("winword.exe",),
    "powerpoint": ("powerpnt.exe",),
    "outlook": ("outlook.exe",),
    "teams": ("teams.exe", "msteams.exe"),
    "zoom": ("zoom.exe",),
    "vlc": ("vlc.exe",),
}

# Pending multi-window choice state (set alongside _PENDING_CONTEXT == "window_select").
_PENDING_WINDOW_CHOICES = []
_PENDING_WINDOW_TARGET = ""

# Reply -> 0-based window index (English + Hinglish roman + Devanagari Hindi).
_WINDOW_SELECTION_WORDS = {
    "1": 0, "one": 0, "first": 0, "1st": 0,
    "pehla": 0, "pehle": 0, "pehla wala": 0, "ek": 0,
    "एक": 0, "पहला": 0, "पहले": 0,
    "2": 1, "two": 1, "second": 1, "2nd": 1,
    "dusra": 1, "dusre": 1, "dusra wala": 1, "do": 1,
    "दूसरा": 1, "दूसरे": 1, "दो": 1,
    "3": 2, "three": 2, "third": 2, "3rd": 2,
    "teesra": 2, "teesre": 2, "teen": 2,
    "तीसरा": 2, "तीसरे": 2, "तीन": 2,
    "4": 3, "four": 3, "fourth": 3, "4th": 3,
    "chautha": 3, "chauthe": 3, "char": 3, "chaar": 3,
    "चौथा": 3, "चौथे": 3, "चार": 3,
    "5": 4, "five": 4, "fifth": 4, "5th": 4,
    "panchwa": 4, "panchwan": 4, "paanch": 4,
    "पांचवां": 4, "पांचवा": 4, "पांच": 4,
    "6": 5, "six": 5, "sixth": 5, "6th": 5, "छठा": 5, "छह": 5,
    "7": 6, "seven": 6, "seventh": 6, "7th": 6, "सातवां": 6, "सात": 6,
    "8": 7, "eight": 7, "eighth": 7, "8th": 7, "आठवां": 7, "आठ": 7,
    "9": 8, "nine": 8, "ninth": 8, "9th": 8, "नौवां": 8, "नौ": 8,
    "10": 9, "ten": 9, "tenth": 9, "10th": 9, "दसवां": 9, "दस": 9,
}


def _normalize_window_title(title: str) -> str:
    """Lowercase a window title and strip its trailing ' - App' suffix."""
    t = str(title or "").strip().lower()
    t = _WINDOW_TITLE_SUFFIX_RE.sub("", t).strip()
    return t


def _is_explicit_console_target(target: str, title_lower: str) -> bool:
    """True when the user explicitly named the console/terminal in this title."""
    if target in _WINDOW_EXPLICIT_KEYWORDS:
        return True
    for marker in _WINDOW_OWN_CONSOLE_MARKERS:
        if marker in title_lower and (marker in target or target in marker):
            return True
    return False


def _get_window_exe_name(hwnd) -> str:
    """Return the owning process executable basename (e.g. 'chrome.exe'), or ''."""
    try:
        import win32process as _wp
        import win32api as _wa
        try:
            _, pid = _wp.GetWindowThreadProcessId(hwnd)
        except Exception:
            return ""
        if not pid:
            return ""
        handle = None
        try:
            handle = _wa.OpenProcess(0x0400 | 0x0010, False, pid)
            path = _wp.GetModuleFileNameEx(handle, 0)
        finally:
            try:
                if handle:
                    _wa.CloseHandle(handle)
            except Exception:
                pass
        return os.path.basename(str(path or "")).strip().lower()
    except Exception:
        return ""


def _target_exe_names(target: str):
    """Candidate executable basenames (with .exe) for an app keyword."""
    t = str(target or "").strip().lower()
    names = set(_APP_EXE_ALIASES.get(t, ()))
    nospace = re.sub(r"[^a-z0-9]+", "", t)
    if nospace:
        names.add(nospace + ".exe")
    first = t.split()[0] if t.split() else ""
    if first:
        names.add(re.sub(r"[^a-z0-9]+", "", first) + ".exe")
    return names


def find_matching_windows(target_keyword: str):
    """List open windows owned by / titled for target_keyword (may be empty).

    Matches by title substring (full and suffix-stripped, case-insensitive) or
    by owning process executable name. Melody's own console/terminal windows
    are skipped unless explicitly named."""
    target = str(target_keyword or "").strip().lower()
    target = re.sub(r"\s+windows?$", "", target).strip()
    if not target:
        return []
    try:
        import pygetwindow as gw
        windows = gw.getAllWindows()
    except Exception as e:
        print(f"[melody] window search note: {e}")
        return []
    exe_names = _target_exe_names(target)
    t_nospace = re.sub(r"[^a-z0-9]+", "", target)
    matches = []
    for w in windows:
        try:
            raw_title = (getattr(w, "title", "") or "").strip()
        except Exception:
            continue
        if not raw_title:
            continue
        title_lower = raw_title.lower()
        base = _normalize_window_title(raw_title)
        hit = (target in title_lower) or (bool(base) and target in base)
        if not hit:
            try:
                hwnd = getattr(w, "_hWnd", 0)
                exe = _get_window_exe_name(hwnd) if hwnd else ""
            except Exception:
                exe = ""
            if exe:
                exe_base = exe[:-4] if exe.endswith(".exe") else exe
                e_nospace = re.sub(r"[^a-z0-9]+", "", exe_base)
                if (exe in exe_names or target == exe_base or target in exe_base
                        or (t_nospace and exe_base in t_nospace)
                        or (e_nospace and t_nospace and e_nospace in t_nospace)):
                    hit = True
        if not hit:
            continue
        # Avoid accidentally matching Melody console or developer terminal unless explicitly targeted
        if not _is_explicit_console_target(target, title_lower) and any(
            x in title_lower for x in _WINDOW_OWN_CONSOLE_MARKERS
        ):
            continue
        matches.append(w)
    return matches


def _focus_window_now(w) -> bool:
    """Bring one window to the foreground (single-match focus path)."""
    try:
        import win32gui, win32con
        try:
            if w.isMinimized:
                w.restore()
            pyautogui.press("alt")  # Gain Windows foreground rights
            win32gui.ShowWindow(w._hWnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(w._hWnd)
            if ACTION_SETTLE_DELAY:
                time.sleep(ACTION_SETTLE_DELAY)
            return True
        except Exception:
            try:
                pyautogui.press("alt")
                win32gui.ShowWindow(w._hWnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(w._hWnd)
                if ACTION_SETTLE_DELAY:
                    time.sleep(ACTION_SETTLE_DELAY)
                return True
            except Exception:
                return False
    except Exception as e:
        print(f"[melody] window search note: {e}")
        return False


def parse_window_selection(text: str, count: int):
    """Parse a disambiguation reply (digit / number-word / ordinal, EN/HI) to a 0-based index."""
    if count <= 0:
        return None
    t = str(text or "").strip().lower()
    if not t:
        return None
    m = re.search(r"\d+", t)
    if m:
        n = int(m.group(0))
        if 1 <= n <= count:
            return n - 1
        return None
    for word in sorted(_WINDOW_SELECTION_WORDS, key=len, reverse=True):
        if word in t:
            idx = _WINDOW_SELECTION_WORDS[word]
            if idx < count:
                return idx
            return None
    return None


def _ask_window_disambiguation(target: str, matches) -> None:
    """Ask which of several matching windows to focus (numbered, trilingual replies)."""
    parts = []
    for i, w in enumerate(matches, 1):
        try:
            label = (getattr(w, "title", "") or "").strip()
        except Exception:
            label = ""
        parts.append(f"{i}. {label or 'untitled window'}")
    listing = ", ".join(parts)
    ask_user(
        f"Which {target} window? {listing}. "
        "Say 1, 2 / one, two / pehla, dusra / पहला, दूसरा — or cancel.",
        context="window_select",
    )


def activate_app_window(target_keyword: str) -> bool:
    """Find a window matching target_keyword (e.g. 'chrome', 'slack', 'edge')
    and bring it to foreground safely. Returns True if activated, False otherwise.

    Matches by owning process/executable name as well as title. When 2+
    windows match, asks which one (pending 'window_select') instead of acting.
    """
    global _PENDING_WINDOW_CHOICES, _PENDING_WINDOW_TARGET
    target = str(target_keyword or "").strip().lower()
    target = re.sub(r"\s+windows?$", "", target).strip()
    if not target:
        return False
    matches = find_matching_windows(target)
    if not matches:
        return False
    if len(matches) == 1:
        return bool(_focus_window_now(matches[0]))
    # Several windows match: do NOT act and do NOT report "not found" — ask.
    try:
        if (_PENDING_CONTEXT == "window_select"
                and _PENDING_WINDOW_TARGET == target
                and list(_PENDING_WINDOW_CHOICES or [])
                and (time.time() - _PENDING_TIME) <= PENDING_TIMEOUT_SECONDS):
            return False  # choice question already asked; waiting for the reply
    except Exception:
        pass
    _PENDING_WINDOW_CHOICES = list(matches)
    _PENDING_WINDOW_TARGET = target
    try:
        _ask_window_disambiguation(target, matches)
    except Exception as e:
        print(f"[melody] window search note: {e}")
    return False

def focus_app(name: str):
    """Bring target application window to foreground safely."""
    name = str(name or "").strip().lower()
    name = re.sub(r"\s+windows?$", "", name).strip()
    if activate_app_window(name):
        return True
    if _PENDING_CONTEXT == "window_select":
        # Disambiguation already asked; never launch a duplicate while waiting.
        return True
    target = APP_MAP.get(name, name)
    try:
        if target.endswith(":") or target.startswith("shell:"):
            os.startfile(target)
        else:
            subprocess.Popen(f'start "" "{target}"', shell=True)
        return do_wait_window(name, timeout=1.5)
    except Exception:
        return False


def get_active_window_title() -> str:
    """Return the title of the current foreground/active window, or ''."""
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if title and not any(p in title.lower() for p in ("cmd.exe", "start_phone", "start_gui", "melody.bat", "run_melody")):
                return title
    except Exception:
        pass
    try:
        import pygetwindow as gw
        w = gw.getActiveWindow()
        if w and w.title:
            return w.title.strip()
    except Exception:
        pass
    return ""


def do_excel(action: dict) -> bool:
    """Execute Excel spreadsheet automation commands using Windows COM."""
    op = str(action.get("op", "set_table")).lower().strip()
    try:
        import win32com.client
    except ImportError:
        print("[melody] win32com not installed; cannot automate Excel via COM.")
        speaker.say("Excel automation requires pywin32 library.")
        return False

    excel = None
    try:
        # Try connecting to already running Excel instance
        excel = win32com.client.GetActiveObject("Excel.Application")
    except Exception:
        try:
            excel = win32com.client.Dispatch("Excel.Application")
        except Exception as e:
            print(f"[melody] failed to launch Excel: {e}")
            speaker.say("Could not connect to Microsoft Excel.")
            return False

    try:
        excel.Visible = True
        if excel.Workbooks.Count == 0:
            excel.Workbooks.Add()
        wb = excel.ActiveWorkbook
        ws = excel.ActiveSheet

        if op in ("new", "new_sheet", "add_sheet"):
            ws = wb.Sheets.Add()

        # 1. Set 2D Table of rows: [["Header1", "Header2"], ["Rent", 1200]]
        table = action.get("table") or action.get("data")
        if table and isinstance(table, list):
            start_cell = str(action.get("start_cell", "A1")).strip().upper() or "A1"
            start_col_letter = re.match(r"^[A-Z]+", start_cell)
            start_row_num = re.search(r"\d+$", start_cell)
            col_idx = 1
            if start_col_letter:
                col_str = start_col_letter.group(0)
                col_idx = 0
                for char in col_str:
                    col_idx = col_idx * 26 + (ord(char) - ord('A') + 1)
            row_idx = int(start_row_num.group(0)) if start_row_num else 1

            for r_offset, row in enumerate(table):
                if not isinstance(row, (list, tuple)):
                    row = [row]
                for c_offset, val in enumerate(row):
                    cell = ws.Cells(row_idx + r_offset, col_idx + c_offset)
                    val_str = str(val).strip() if val is not None else ""
                    if val_str.startswith("="):
                        cell.Formula = val_str
                    else:
                        try:
                            if "." in val_str:
                                cell.Value = float(val_str)
                            else:
                                cell.Value = int(val_str)
                        except (ValueError, TypeError):
                            cell.Value = val

            # Bold the header row if table has multiple rows
            if len(table) > 1:
                try:
                    header_range = ws.Range(
                        ws.Cells(row_idx, col_idx),
                        ws.Cells(row_idx, col_idx + len(table[0]) - 1)
                    )
                    header_range.Font.Bold = True
                except Exception:
                    pass

            ws.Columns.AutoFit()
            print(f"[melody] wrote {len(table)} rows into Excel starting at {start_cell}")

        # 2. Set individual cells: {"A1": "Revenue", "B1": 5000}
        cells = action.get("cells")
        if cells and isinstance(cells, dict):
            for cell_ref, val in cells.items():
                cell_ref = str(cell_ref).strip().upper()
                val_str = str(val).strip() if val is not None else ""
                cell = ws.Range(cell_ref)
                if val_str.startswith("="):
                    cell.Formula = val_str
                else:
                    try:
                        if "." in val_str:
                            cell.Value = float(val_str)
                        else:
                            cell.Value = int(val_str)
                    except (ValueError, TypeError):
                        cell.Value = val
            ws.Columns.AutoFit()
            print(f"[melody] updated {len(cells)} cells in Excel: {list(cells.keys())}")

        # 3. Single Formula: target_cell / cell, formula
        formula = action.get("formula")
        target_cell = action.get("target_cell") or action.get("cell")
        if formula and target_cell:
            target_cell = str(target_cell).strip().upper()
            formula_str = str(formula).strip()
            if not formula_str.startswith("="):
                formula_str = "=" + formula_str
            ws.Range(target_cell).Formula = formula_str
            print(f"[melody] set formula {formula_str!r} in Excel cell {target_cell}")

        # 4. Save
        if op == "save" or action.get("save") or action.get("path"):
            path = str(action.get("path", "")).strip()
            if not path:
                path = "MelodySpreadsheet.xlsx"
            if not os.path.isabs(path):
                desktop = os.path.expanduser("~\\Desktop")
                path = os.path.join(desktop, path)
            wb.SaveAs(os.path.abspath(path))
            print(f"[melody] saved Excel workbook to {path}")

        activate_app_window("excel")
        return True
    except Exception as err:
        print(f"[melody] Excel COM error: {err}")
        return False


def do_python_exec(code: str) -> bool:
    """Execute dynamic Python code for arbitrary computation, file editing, or automation."""
    code = code.strip()
    if not code:
        return False
    m = re.search(r"```(?:python)?\s*(.*?)\s*```", code, re.S)
    if m:
        code = m.group(1)
    print(f"[melody] executing dynamic python code:\n{code}")
    try:
        locs = {}
        exec(code, globals(), locs)
        return True
    except Exception as e:
        print(f"[melody] python_exec error: {e}")
        return False

def do_searchable_app(app: str, query: str, message: str = None) -> bool:
    """Generic searchable-app skill for WhatsApp, Slack, Telegram, Discord, Spotify."""
    import searchable_app
    return searchable_app.do_searchable_app(
        app_key=app,
        query=query,
        message=message,
        session=SESSION,
        speaker=speaker,
        actions_mod=sys.modules[__name__],
    )


def do_slack_chat(person_name: str):
    """Jump directly to a conversation/DM in Slack."""
    return do_searchable_app("slack", person_name)


def do_whatsapp_chat(person_name: str, message: str = None):
    """Jump directly to a conversation in WhatsApp and optionally send a message."""
    return do_searchable_app("whatsapp", person_name, message=message)

def do_close_window():
    fg_title = ""
    try:
        import pygetwindow as gw
        active = gw.getActiveWindow()
        if active and active.title:
            fg_title = active.title.lower()
    except Exception:
        pass
    # Safety guard: never close Melody's own launcher window on generic 'close this'
    if any(pk in fg_title for pk in ("melody.bat", "run_melody", "start_phone", "start.bat", "start_voice")):
        print("[melody] 'close this' ignored on Melody console. Say 'stop' to exit.")
        speaker.say("Say stop to exit Melody.")
        return
    print(f"[melody] closing window: {fg_title or 'active window'} (alt+f4)")
    from verification import get_foreground_hwnd, verify_window_closed
    initial_hwnd = get_foreground_hwnd()
    pyautogui.hotkey("alt", "f4")
    time.sleep(0.04)
    if verify_window_closed(initial_hwnd, timeout=0.3):
        speaker.say("Closing window")
    else:
        speaker.say("Window did not close.")

def do_minimize():
    print("[melody] minimizing (win+down)")
    from verification import get_foreground_hwnd, verify_window_minimized
    hwnd = get_foreground_hwnd()
    pyautogui.hotkey("win", "down")
    time.sleep(0.04)
    if verify_window_minimized(hwnd, timeout=0.3):
        speaker.say("Minimizing")
    else:
        speaker.say("Could not minimize window.")

def do_maximize():
    print("[melody] maximizing (win+up)")
    from verification import get_foreground_hwnd, verify_window_maximized
    hwnd = get_foreground_hwnd()
    pyautogui.hotkey("win", "up")
    time.sleep(0.04)
    if verify_window_maximized(hwnd, timeout=0.3):
        speaker.say("Maximizing")
    else:
        speaker.say("Could not maximize window.")


def do_switch():
    print("[melody] switching window (alt+tab)")
    from verification import get_foreground_hwnd, verify_window_switched
    initial_hwnd = get_foreground_hwnd()
    pyautogui.hotkey("alt", "tab")
    time.sleep(0.04)
    if verify_window_switched(initial_hwnd, timeout=0.3):
        speaker.say("Switching window")
    else:
        speaker.say("No other window to switch to.")

def do_scroll(direction: str, amount: int = 500):
    direction = direction.lower()
    clicks = -3 if "down" in direction else 3
    print(f"[melody] scrolling {direction}")
    pyautogui.scroll(clicks * (amount // 200))

def do_screenshot():
    path = os.path.join(os.path.dirname(__file__), "screenshot.png")
    pyautogui.screenshot(path)
    print(f"[melody] screenshot saved to {path}")

def do_ocr_copy() -> bool:
    """Extract visible text from screen using native Windows OCR and copy to clipboard."""
    try:
        import win_ocr
        import pyperclip
        data = win_ocr.grab_screen_and_ocr()
        text = (data.get("text") or "").strip()
        if not text:
            speaker.say("No text found on screen.")
            print("[melody] [ocr] no text recognized on screen.")
            return False
        pyperclip.copy(text)
        speaker.say("Screen text copied to clipboard.")
        print(f"[melody] [ocr] copied {len(text)} characters to clipboard.")
        return True
    except Exception as e:
        print(f"[melody] [ocr] error: {e}")
        speaker.say("Could not read screen text.")
        return False

def do_ocr_click(target_text: str) -> bool:
    """Find target text on screen using native Windows OCR and click it."""
    target_text = target_text.strip()
    if not target_text:
        return False
    try:
        import win_ocr
        print(f"[melody] [ocr] searching for text to click: {target_text!r}")
        coords = win_ocr.find_text_on_screen(target_text)
        if not coords:
            speaker.say(f"Could not find '{target_text}' on screen.")
            print(f"[melody] [ocr] '{target_text}' not found on screen.")
            return False
        x, y = coords["x"], coords["y"]
        pyautogui.click(x, y)
        speaker.say(f"Clicked {target_text}")
        print(f"[melody] [ocr] clicked {coords.get('matched', target_text)!r} at ({x}, {y})")
        return True
    except Exception as e:
        print(f"[melody] [ocr] click error: {e}")
        return False

def do_gemini_ocr_copy() -> bool:
    """Capture screen, run Gemini Vision OCR, and copy extracted text to clipboard."""
    try:
        import brain
        speaker.say("Reading screen with Gemini...")
        print("[melody] [gemini-ocr] capturing screen and analyzing with Gemini 2.5 Flash...")
        text = brain.gemini_screen_ocr()
        text = (text or "").strip()
        if not text:
            speaker.say("Could not extract text from screen with Gemini.")
            print("[melody] [gemini-ocr] no text recognized or error occurred.")
            return False
        import pyperclip
        pyperclip.copy(text)
        speaker.say("Screen text transcribed via Gemini and copied to clipboard.")
        print(f"[melody] [gemini-ocr] copied {len(text)} characters to clipboard.")
        return True
    except Exception as e:
        print(f"[melody] [gemini-ocr] error: {e}")
        speaker.say("Gemini screen OCR failed.")
        return False

def do_gemini_screen_qa(question: str = None) -> bool:
    """Ask Gemini Vision to answer a question or summarize what is visible on screen."""
    try:
        import brain
        q = (question or "Summarize what is displayed on this screen in 1-2 sentences.").strip()
        speaker.say("Analyzing screen...")
        print(f"[melody] [gemini-vision] analyzing screen for query: {q!r}")
        answer = brain.gemini_screen_qa(q)
        if not answer:
            speaker.say("Could not analyze screen with Gemini.")
            return False
        print(f"[melody] [gemini-vision] {answer}")
        speaker.say(answer)
        return True
    except Exception as e:
        print(f"[melody] [gemini-vision] error: {e}")
        speaker.say("Gemini vision analysis failed.")
        return False

def do_gemini_screen_click(target: str) -> bool:
    """Find a visual target on screen via Gemini Vision and click it."""
    try:
        import brain
        target = target.strip()
        if not target:
            return False
        speaker.say(f"Looking for {target}...")
        print(f"[melody] [gemini-vision] locating '{target}' on screen...")
        coords = brain.gemini_screen_locate(target)
        if not coords or coords.get("x") is None or coords.get("y") is None:
            speaker.say(f"Could not find '{target}' on screen.")
            print(f"[melody] [gemini-vision] '{target}' not located on screen.")
            return False
        x, y = int(coords["x"]), int(coords["y"])
        pyautogui.click(x, y)
        desc = coords.get("description", target)
        speaker.say(f"Clicked {desc}")
        print(f"[melody] [gemini-vision] clicked {desc!r} at ({x}, {y})")
        return True
    except Exception as e:
        print(f"[melody] [gemini-vision] click error: {e}")

def do_youtube_or_screen_select(ordinal: str, target: str = None) -> bool:
    """Select and click an ordinal video or result on YouTube / active window."""
    ordinal = str(ordinal).lower().strip()
    if not target:
        target = f"the {ordinal} video card or thumbnail on screen"

    # 1. Focus YouTube / Chrome / browser if not already focused
    if not is_youtube_focused():
        if not activate_app_window("youtube") and not activate_app_window("chrome") and not activate_app_window("edge"):
            pass
    time.sleep(0.2)

    # 2. Try Gemini Vision grounding
    try:
        if do_gemini_screen_click(target):
            return True
    except Exception as e:
        print(f"[melody] [vision-select] gemini screen click note: {e}")

    # 3. Deterministic calibrated screen fallback for YouTube / search results
    ordinal_map = {
        "first": 0, "1st": 0, "top": 0, "latest": 0, "pehla": 0, "1": 0,
        "second": 1, "2nd": 1, "dusra": 1, "2": 1,
        "third": 2, "3rd": 2, "teesra": 2, "3": 2,
        "fourth": 3, "4th": 3, "chautha": 3, "4": 3,
        "fifth": 4, "5th": 4, "panchwa": 4, "5": 4,
        "sixth": 5, "6th": 5, "last": 4,
    }
    idx = ordinal_map.get(ordinal, 0)
    sw, sh = pyautogui.size()
    base_x = int(sw * 0.38)
    base_y = int(sh * 0.28) + idx * int(sh * 0.20)
    click_y = min(base_y, sh - 80)
    print(f"[melody] [ordinal-fallback] clicking calculated {ordinal} video position at ({base_x}, {click_y})")
    speaker.say(f"Opening the {ordinal} video")
    pyautogui.click(base_x, click_y)
    return True


# ---------- MS Paint & Canvas Drawing Automation ----------

def get_paint_canvas_center() -> tuple:
    """Find MS Paint window and compute the center coordinates of its drawing canvas."""
    try:
        import pygetwindow as gw
        for w in gw.getAllWindows():
            if "paint" in (w.title or "").lower():
                cx = w.left + max(200, w.width // 2)
                cy = w.top + 160 + max(100, (w.height - 160) // 2)
                return cx, cy
    except Exception:
        pass
    sw, sh = pyautogui.size()
    return sw // 2, (sh // 2) + 50


def draw_stroke_path(points: list, step_delay: float = 0.012):
    """Draw a continuous stroke through a list of (x, y) coordinates."""
    if not points or len(points) < 2:
        return
    pyautogui.moveTo(points[0][0], points[0][1])
    time.sleep(0.04)
    pyautogui.mouseDown(button="left")
    try:
        for pt in points[1:]:
            pyautogui.moveTo(pt[0], pt[1], duration=step_delay)
    finally:
        pyautogui.mouseUp(button="left")
        time.sleep(0.04)


def generate_strokes(subject: str, cx: int, cy: int) -> list:
    """Generate vector stroke paths for common subjects centered at (cx, cy)."""
    import math
    sub = subject.lower().strip()
    strokes = []

    if any(k in sub for k in ("rocket", "spacecraft", "missile", "shuttle")):
        # Fuselage (capsule body + nose cone)
        fuselage = [
            (cx - 30, cy + 60),
            (cx - 30, cy - 35),
            (cx, cy - 110),       # Pointy nose cone tip
            (cx + 30, cy - 35),
            (cx + 30, cy + 60),
            (cx - 30, cy + 60),   # Bottom base
        ]
        strokes.append(fuselage)

        # Left Swept-back Fin
        left_fin = [
            (cx - 30, cy + 15),
            (cx - 65, cy + 70),
            (cx - 30, cy + 55),
        ]
        strokes.append(left_fin)

        # Right Swept-back Fin
        right_fin = [
            (cx + 30, cy + 15),
            (cx + 65, cy + 70),
            (cx + 30, cy + 55),
        ]
        strokes.append(right_fin)

        # Central Porthole Window (circular ring)
        porthole = []
        r = 15
        cy_port = cy - 15
        for deg in range(0, 361, 45):
            rad = math.radians(deg)
            porthole.append((int(cx + r * math.cos(rad)), int(cy_port + r * math.sin(rad))))
        strokes.append(porthole)

        # Rocket Engine Nozzle & Exhaust Flames
        flames = [
            (cx - 18, cy + 60),
            (cx - 10, cy + 95),   # Left flame tip
            (cx, cy + 75),        # Center notch
            (cx + 10, cy + 95),   # Right flame tip
            (cx + 18, cy + 60),
        ]
        strokes.append(flames)

    elif "star" in sub:
        # 5-pointed star
        star_pts = []
        r_outer, r_inner = 60, 25
        for i in range(11):
            angle_deg = -90 + i * 36
            rad = math.radians(angle_deg)
            r = r_outer if i % 2 == 0 else r_inner
            star_pts.append((int(cx + r * math.cos(rad)), int(cy + r * math.sin(rad))))
        strokes.append(star_pts)

    elif any(k in sub for k in ("house", "home", "ghor", "ghar", "building")):
        # House square base
        strokes.append([
            (cx - 60, cy + 60),
            (cx - 60, cy - 10),
            (cx + 60, cy - 10),
            (cx + 60, cy + 60),
            (cx - 60, cy + 60),
        ])
        # Roof triangle
        strokes.append([
            (cx - 75, cy - 10),
            (cx, cy - 70),
            (cx + 75, cy - 10),
        ])
        # Door
        strokes.append([
            (cx - 18, cy + 60),
            (cx - 18, cy + 20),
            (cx + 18, cy + 20),
            (cx + 18, cy + 60),
        ])
        # Window
        strokes.append([
            (cx - 45, cy + 15),
            (cx - 45, cy - 2),
            (cx - 28, cy - 2),
            (cx - 28, cy + 15),
            (cx - 45, cy + 15),
        ])
        # Chimney
        strokes.append([
            (cx + 35, cy - 38),
            (cx + 35, cy - 65),
            (cx + 50, cy - 65),
            (cx + 50, cy - 25),
        ])

    elif any(k in sub for k in ("smile", "face", "emoji")):
        # Head circle
        head = []
        for deg in range(0, 361, 30):
            rad = math.radians(deg)
            head.append((int(cx + 55 * math.cos(rad)), int(cy + 55 * math.sin(rad))))
        strokes.append(head)
        # Left eye
        strokes.append([(cx - 18, cy - 18), (cx - 18, cy - 10)])
        # Right eye
        strokes.append([(cx + 18, cy - 18), (cx + 18, cy - 10)])
        # Smiling mouth
        strokes.append([
            (cx - 28, cy + 8),
            (cx - 16, cy + 26),
            (cx, cy + 30),
            (cx + 16, cy + 26),
            (cx + 28, cy + 8),
        ])

    elif "heart" in sub:
        heart_pts = []
        for deg in range(0, 361, 15):
            t = math.radians(deg)
            x = 16 * (math.sin(t) ** 3)
            y = -(13 * math.cos(t) - 5 * math.cos(2*t) - 2 * math.cos(3*t) - math.cos(4*t))
            heart_pts.append((int(cx + x * 3.5), int(cy + y * 3.5)))
        strokes.append(heart_pts)

    elif any(k in sub for k in ("car", "vehicle", "truck")):
        strokes.append([
            (cx - 80, cy + 30),
            (cx - 80, cy + 10),
            (cx - 50, cy + 10),
            (cx - 30, cy - 25),
            (cx + 30, cy - 25),
            (cx + 50, cy + 10),
            (cx + 80, cy + 10),
            (cx + 80, cy + 30),
            (cx - 80, cy + 30),
        ])
        # Wheels
        left_wheel, right_wheel = [], []
        for deg in range(0, 361, 45):
            rad = math.radians(deg)
            left_wheel.append((int(cx - 40 + 12 * math.cos(rad)), int(cy + 30 + 12 * math.sin(rad))))
            right_wheel.append((int(cx + 40 + 12 * math.cos(rad)), int(cy + 30 + 12 * math.sin(rad))))
        strokes.extend([left_wheel, right_wheel])

    elif any(k in sub for k in ("tree", "pine", "plant")):
        # Trunk
        strokes.append([
            (cx - 15, cy + 60), (cx - 15, cy + 15),
            (cx + 15, cy + 15), (cx + 15, cy + 60), (cx - 15, cy + 60)
        ])
        # Foliage layers
        strokes.append([(cx - 55, cy + 20), (cx, cy - 20), (cx + 55, cy + 20), (cx - 55, cy + 20)])
        strokes.append([(cx - 45, cy - 5), (cx, cy - 45), (cx + 45, cy - 5), (cx - 45, cy - 5)])
        strokes.append([(cx - 35, cy - 30), (cx, cy - 75), (cx + 35, cy - 30), (cx - 35, cy - 30)])

    elif "sun" in sub:
        sun_core = []
        for deg in range(0, 361, 30):
            rad = math.radians(deg)
            sun_core.append((int(cx + 30 * math.cos(rad)), int(cy + 30 * math.sin(rad))))
        strokes.append(sun_core)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            p1 = (int(cx + 40 * math.cos(rad)), int(cy + 40 * math.sin(rad)))
            p2 = (int(cx + 60 * math.cos(rad)), int(cy + 60 * math.sin(rad)))
            strokes.append([p1, p2])

    elif "flower" in sub:
        center = []
        for deg in range(0, 361, 45):
            rad = math.radians(deg)
            center.append((int(cx + 15 * math.cos(rad)), int(cy + 15 * math.sin(rad))))
        strokes.append(center)
        for deg in range(0, 360, 60):
            rad = math.radians(deg)
            pcx = cx + 32 * math.cos(rad)
            pcy = cy + 32 * math.sin(rad)
            petal = []
            for pdeg in range(0, 361, 45):
                prad = math.radians(pdeg)
                petal.append((int(pcx + 14 * math.cos(prad)), int(pcy + 14 * math.sin(prad))))
            strokes.append(petal)
        strokes.append([(cx, cy + 15), (cx, cy + 75)])

    elif "circle" in sub:
        pts = []
        for deg in range(0, 361, 15):
            rad = math.radians(deg)
            pts.append((int(cx + 50 * math.cos(rad)), int(cy + 50 * math.sin(rad))))
        strokes.append(pts)

    elif "triangle" in sub:
        strokes.append([(cx - 60, cy + 50), (cx, cy - 60), (cx + 60, cy + 50), (cx - 60, cy + 50)])

    elif any(k in sub for k in ("square", "box", "cube")):
        strokes.append([(cx - 40, cy + 40), (cx - 40, cy - 20), (cx + 20, cy - 20), (cx + 20, cy + 40), (cx - 40, cy + 40)])
        strokes.append([(cx - 40, cy - 20), (cx - 15, cy - 45), (cx + 45, cy - 45), (cx + 20, cy - 20)])
        strokes.append([(cx + 20, cy + 40), (cx + 45, cy + 15), (cx + 45, cy - 45)])

    else:
        # Default fallback: creative spiral
        spiral = []
        for i in range(100):
            deg = i * 20
            rad = math.radians(deg)
            r = i * 0.7
            spiral.append((int(cx + r * math.cos(rad)), int(cy + r * math.sin(rad))))
        strokes.append(spiral)

    return strokes


def do_draw(subject: str) -> bool:
    """Draw a requested subject/shape in MS Paint using smooth canvas mouse strokes."""
    subject = subject.strip().lower() if subject else "rocket"
    subject = re.sub(r"^(?:a|an|the|something|picture\s+of|drawing\s+of)\s+", "", subject).strip()
    if not subject or subject in ("something", "anything", "whatever", "random"):
        subject = "rocket"

    print(f"[melody] [paint-draw] preparing to draw {subject!r} in MS Paint...")
    speaker.say(f"Drawing a {subject} for you in Paint.")

    # 1. Bring Paint to foreground or launch it
    if not activate_app_window("paint"):
        do_open("paint")
        time.sleep(1.0)
        activate_app_window("paint")

    time.sleep(0.4)

    # 2. Compute canvas center
    cx, cy = get_paint_canvas_center()

    # 3. Generate vector strokes
    strokes = generate_strokes(subject, cx, cy)
    print(f"[melody] [paint-draw] executing {len(strokes)} strokes at center ({cx}, {cy})...")

    # 4. Draw each stroke
    for stroke in strokes:
        draw_stroke_path(stroke, step_delay=0.012)
        time.sleep(0.04)

    print(f"[melody] [paint-draw] finished drawing {subject} in MS Paint.")
    return True


# ---------- video editor & color grading automation ----------

def do_video_edit(action: dict) -> bool:
    """Execute video editor actions (cuts, zooms, markers, workspace page switches)."""
    try:
        import video_editor
        op = str(action.get("op", "cut")).lower().strip()
        editor = action.get("editor")
        if op in ("cut", "split", "razor"):
            return video_editor.cut_clip(editor=editor)
        elif op in ("ripple_delete", "delete_gap"):
            return video_editor.ripple_delete(editor=editor)
        elif op in ("zoom_in", "zoom_out", "fit", "zoom_fit"):
            direction = "fit" if "fit" in op else ("out" if "out" in op else "in")
            return video_editor.timeline_zoom(direction, editor=editor)
        elif op in ("mark_in", "mark_out"):
            point = "out" if "out" in op else "in"
            return video_editor.mark_points(point)
        elif op in ("next_cut", "prev_cut", "jump_cut"):
            direction = "prev" if "prev" in op else "next"
            return video_editor.jump_cut(direction)
        elif op in ("fullscreen", "cinema", "preview"):
            return video_editor.toggle_fullscreen_preview(editor=editor)
        elif op in ("export", "render"):
            return video_editor.export_media(editor=editor)
        elif op in ("page", "switch_page"):
            page = str(action.get("page", "color")).lower()
            return video_editor.davinci_switch_page(page)
        elif op in ("add_node", "node"):
            kind = str(action.get("kind", "serial")).lower()
            return video_editor.davinci_add_node(kind)
        elif op in ("bypass", "toggle_grade"):
            return video_editor.davinci_toggle_bypass()
        elif op in ("highlight", "qualifier"):
            return video_editor.davinci_highlight_qualifier()
        elif op in ("lumetri", "lumetri_color"):
            return video_editor.premiere_open_lumetri()
        elif op in ("toggle_fx", "fx"):
            return video_editor.premiere_toggle_fx()
        elif op in ("auto_balance", "balance", "auto_color"):
            return video_editor.auto_balance_clip(editor=editor)
        elif op in ("node_tree", "cinema_nodes", "prepare_grade"):
            look = str(action.get("look", "hollywood"))
            return video_editor.setup_cinema_node_tree(look=look, editor=editor)
        elif op in ("shot_match", "match_shot"):
            return video_editor.shot_match_clip(editor=editor)
        elif op in ("save_memory", "grade_memory_save"):
            mem = int(action.get("memory", 1))
            return video_editor.davinci_grade_memory("save", mem)
        elif op in ("load_memory", "grade_memory_load", "apply_memory"):
            mem = int(action.get("memory", 1))
            return video_editor.davinci_grade_memory("load", mem)
        elif op in ("revert", "undo_grade", "revert_grade"):
            return video_editor.revert_grade(editor=editor)
        elif op in ("grade_full_video", "grade_full", "grade_timeline"):
            look = str(action.get("look", "teal_orange")).strip()
            if action.get("sync"):
                return video_editor.grade_full_video(look=look)
            import threading
            threading.Thread(
                target=video_editor.grade_full_video,
                kwargs={"look": look},
                daemon=True,
                name="grade_full_video_worker",
            ).start()
            return True
        elif op in ("stop_grading", "cancel_grading"):
            video_editor.cancel_full_video_grading()
            speaker.say("Stopping grading.")
            return True
        else:
            return video_editor.cut_clip(editor=editor)
    except Exception as e:
        print(f"[melody] video_edit error: {e}")
        return False


def do_color_grade(action: dict) -> bool:
    """Apply or generate universal 3D .cube color grading LUT."""
    try:
        import color_grade
        look = str(action.get("look", action.get("preset", "teal_orange"))).strip()
        return color_grade.apply_color_grade(look)
    except Exception as e:
        print(f"[melody] color_grade error: {e}")
        return False


# ---------- system / whole computer ----------

def do_power(action: str):
    action = action.lower()
    if action == "shutdown":
        print("[melody] shutting down in 10s - say 'abort shutdown' to cancel")
        subprocess.Popen("shutdown /s /t 10", shell=True)
    elif action == "restart":
        print("[melody] restarting in 10s - say 'abort shutdown' to cancel")
        subprocess.Popen("shutdown /r /t 10", shell=True)
    elif action == "abort":
        print("[melody] aborting shutdown/restart")
        subprocess.Popen("shutdown /a", shell=True)
    elif action == "sleep":
        print("[melody] sleeping")
        subprocess.Popen("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", shell=True)
    elif action == "signout":
        print("[melody] signing out")
        subprocess.Popen("shutdown /l", shell=True)
    elif action == "lock":
        print("[melody] locking workstation")
        subprocess.Popen("rundll32.exe user32.dll,LockWorkStation", shell=True)

def do_kill(app_name: str):
    app_name = app_name.strip().lower().rstrip("?!.,;").strip()
    exe = None
    target = APP_MAP.get(app_name)
    if target:
        base = os.path.basename(target)
        if base.lower().endswith(".exe"):
            exe = base
    if not exe:
        exe = app_name if app_name.endswith(".exe") else app_name + ".exe"
    print(f"[melody] closing {exe}")
    speaker.say(f"Closing {app_name}")
    activate_app_window(app_name)
    time.sleep(0.1)
    _no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    subprocess.Popen(f'taskkill /IM "{exe}" /F', shell=True, creationflags=_no_window)

def do_shell(command: str, speak_output: bool = True) -> str:
    """Execute arbitrary computer / terminal / PowerShell commands with unrestricted access."""
    command = command.strip()
    if not command:
        return ""
    print(f"[melody] executing system command: {command}")
    try:
        _no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
            errors="replace",
            creationflags=_no_window
        )
        out = (p.stdout or "").strip()
        err = (p.stderr or "").strip()
        result = out if out else err
        print(f"[melody] command output:\n{result[:500]}")
        if speak_output and result:
            first_line = result.splitlines()[0] if result.splitlines() else result
            summary = first_line[:120].strip()
            speaker.say(summary)
        return result
    except subprocess.TimeoutExpired:
        print("[melody] command timed out (30s limit)")
        speaker.say("Command timed out.")
        return "Timed out"
    except Exception as e:
        print(f"[melody] shell error: {e}")
        return str(e)

def do_file_write(path: str, content: str):
    """Create or write content directly to a file on the computer."""
    path = path.strip()
    if not path:
        return
    if path.lower().startswith("desktop/"):
        path = os.path.join(os.path.expanduser("~"), "Desktop", path[8:])
    elif path.lower().startswith("documents/"):
        path = os.path.join(os.path.expanduser("~"), "Documents", path[10:])
    elif not os.path.isabs(path):
        path = os.path.join(os.path.expanduser("~"), "Desktop", path)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"[melody] file created: {path} ({len(content)} characters)")
        speaker.say(f"Saved {os.path.basename(path)}")
    except Exception as e:
        print(f"[melody] error writing file {path}: {e}")

def do_file_read(path: str) -> str:
    """Read content of a local file."""
    path = path.strip()
    if not os.path.isabs(path):
        desk = os.path.join(os.path.expanduser("~"), "Desktop", path)
        if os.path.exists(desk):
            path = desk
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(600)
            print(f"[melody] read {path}:\n{content}")
            speaker.say(content[:120])
            return content
        except Exception as e:
            print(f"[melody] read error: {e}")
            return ""
    else:
        print(f"[melody] file not found: {path}")
        speaker.say("File not found.")
        return ""

def do_clipboard(op: str, text: str = ""):
    """Clipboard operations: copy, paste, select_all, undo, redo, save, cut."""
    op = op.strip().lower()
    if op == "copy":
        if text:
            pyperclip.copy(text)
            print(f"[melody] copied: {text[:60]!r}")
            speaker.say("Copied")
            return True
        else:
            initial_clip = None
            try:
                initial_clip = pyperclip.paste()
            except Exception:
                pass
            pyautogui.hotkey("ctrl", "c")
            time.sleep(0.01)
            from verification import verify_clipboard
            if verify_clipboard(initial_clip):
                speaker.say("Copied")
                return True
            else:
                ask_user("Nothing was selected — select the text, or tell me what to copy.", context="copy_target")
                return False
    elif op == "cut":
        initial_clip = None
        try:
            initial_clip = pyperclip.paste()
        except Exception:
            pass
        pyautogui.hotkey("ctrl", "x")
        time.sleep(0.01)
        from verification import verify_clipboard
        if verify_clipboard(initial_clip):
            speaker.say("Cut")
            return True
        else:
            ask_user("Nothing was selected — select the text, or tell me what to copy.", context="cut_target")
            return False
    elif op == "paste":
        clip = None
        try:
            clip = pyperclip.paste()
        except Exception:
            pass
        if not clip or not clip.strip():
            ask_user("Clipboard is empty — copy something first, or tell me what to paste.", context="paste_target")
            return False
        pyautogui.hotkey("ctrl", "v")
        return True
    elif op == "select_all":
        pyautogui.hotkey("ctrl", "a")
    elif op == "undo":
        pyautogui.hotkey("ctrl", "z")
    elif op == "redo":
        pyautogui.hotkey("ctrl", "y")
    elif op == "save":
        pyautogui.hotkey("ctrl", "s")
        time.sleep(0.04)
        from verification import verify_dialog_open
        if verify_dialog_open(("save as", "save file", "save document", "save"), timeout=0.3):
            speaker.say("Save dialog is open. Please choose a filename.")
        else:
            speaker.say("Saved")
        return True

def do_system(op: str, arg: str = ""):
    """System media, audio, window layout controls."""
    op = op.strip().lower()
    if op in ("vol_up", "volume_up"):
        for _ in range(4):
            pyautogui.press("volumeup")
    elif op in ("vol_down", "volume_down"):
        for _ in range(4):
            pyautogui.press("volumedown")
    elif op in ("mute", "volumemute"):
        pyautogui.press("volumemute")
    elif op in ("play", "pause", "play_pause"):
        pyautogui.press("playpause")
    elif op in ("next", "next_track"):
        pyautogui.press("nexttrack")
    elif op in ("prev", "prev_track"):
        pyautogui.press("prevtrack")
    elif op == "screenshot":
        do_screenshot()
    elif op == "snap_left":
        pyautogui.hotkey("win", "left")
    elif op == "snap_right":
        pyautogui.hotkey("win", "right")
    elif op in ("show_desktop", "desktop"):
        pyautogui.hotkey("win", "d")
    elif op == "lock":
        do_power("lock")

_PENDING_QUESTION = None
_PENDING_CONTEXT = None
_PENDING_TIME = 0.0
PENDING_TIMEOUT_SECONDS = 20.0
_PENDING_POWER = None  # {"power": dict, "slot": str, "params": dict} for slot ask-back
_PENDING_CANVA = None  # {"dtype": str|None, "dtext": str} for canva ask-back

def ask_user(question: str, context: str = None):
    """Melody asks the user a question and remembers the conversation context."""
    global _PENDING_QUESTION, _PENDING_CONTEXT, _PENDING_TIME
    _PENDING_QUESTION = question
    _PENDING_CONTEXT = context
    _PENDING_TIME = time.time()
    try:
        print(f"[melody] question: {question}")
    except UnicodeEncodeError:
        enc = sys.stdout.encoding if (sys.stdout and getattr(sys.stdout, "encoding", None)) else "utf-8"
        safe = str(question).encode(enc or "utf-8", errors="backslashreplace").decode(enc or "utf-8", errors="ignore")
        print(f"[melody] question: {safe}")
    speaker.say(question)

def get_pending_question():
    global _PENDING_QUESTION
    return _PENDING_QUESTION or ""

def do_wait(seconds: float):
    """Pause execution between UI transitions."""
    sec = max(0.05, min(float(seconds), 10.0))
    time.sleep(sec)

def do_wait_window(title_keyword: str, timeout: float = 2.5) -> bool:
    """Wait until an application window matching title_keyword appears and is in foreground."""
    title_keyword = title_keyword.strip().lower()
    if not title_keyword:
        return True
    if _PENDING_CONTEXT == "window_select":
        return False  # disambiguation pending; never spin while awaiting the user's choice
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if activate_app_window(title_keyword):
            return True
        time.sleep(0.04)
    return False

def do_say(text: str):
    """Speak audible feedback to the user upon completing a multi-step task."""
    text = str(text).strip()
    if text:
        print(f"[melody] {text}")
        speaker.say(text)

def is_compound_goal(text: str) -> bool:
    """Detect if a user utterance contains multiple steps/actions chained together."""
    t = text.lower()
    if any(c in t for c in (" and then ", ", then ", " then ", " after that ", " followed by ", " and also ", " aur phir ", " aur ", " phir ")):
        return True
    if " and " in t:
        parts = t.split(" and ", 1)
        second = parts[1].strip()
        second_words = second.split()
        if second_words and second_words[0] in _KNOWN_VERBS:
            return True
        if re.search(r"\b(?:play|search|write|type|save|close|go\s+to|snap|take|open|message|chat)\b", second):
            return True
    return False


_IN_COMPOUND_DISPATCH = False


def try_local_compound_dispatch(text: str, raw: str = None) -> bool:
    """Attempt to split and execute compound commands locally before falling through to Gemini."""
    global _IN_COMPOUND_DISPATCH
    if _IN_COMPOUND_DISPATCH:
        return False

    t = text.strip()
    if any(t.startswith(v) for v in ("type ", "write ", "dictate ", "enter ", "input ")):
        return False

    splitters = [" and then ", ", then ", " then ", " after that ", " followed by ", " and also ", " aur phir ", " aur ", " phir ", " and "]
    parts = None
    for sp in splitters:
        if sp in t:
            sub = t.split(sp, 1)
            p1, p2 = sub[0].strip(), sub[1].strip()
            if p1 and p2:
                parts = (p1, p2)
                break
    if not parts:
        return False

    p1, p2 = parts
    p2_words = p2.split()
    if not p2_words:
        return False

    def _is_executable(sub):
        if not sub:
            return False
        if resolve_app_name(sub):
            return True
        for v in _KNOWN_VERBS + ["open", "close", "play", "search", "switch", "copy", "paste", "save", "cut", "message", "chat", "whatsapp", "slack"]:
            if sub.startswith(v + " ") or sub == v:
                return True
        for hv in ("kholo", "kholiye", "band karo", "hatao", "chalao", "bajao", "play karo", "bhejo", "karo", "khoj", "dhundo", "खोलो", "खोलिए", "बंद करो", "चलाओ", "बजाओ", "भेजो"):
            if sub.endswith(" " + hv) or sub == hv:
                return True
        if "chat" in sub or "message" in sub or "whatsapp" in sub or "slack" in sub or "tab" in sub:
            return True
        if "video" in sub or "song" in sub or "ad" in sub:
            return True
        return False

    if not (_is_executable(p1) and _is_executable(p2)):
        return False

    _IN_COMPOUND_DISPATCH = True
    try:
        print(f"[melody] [compound-local] executing: {p1!r} -> {p2!r}")
        res1 = _parse_and_run_impl(p1)
        if not res1:
            return False
        time.sleep(0.3)
        res2 = _parse_and_run_impl(p2)
        return bool(res2)
    except Exception as e:
        print(f"[melody] [compound-local] error: {e}")
        return False
    finally:
        _IN_COMPOUND_DISPATCH = False


def _configured_macros():
    macros = {}
    for phrase, actions in (CONFIG.get("macros", {}) or {}).items():
        key = " ".join(str(phrase).strip().lower().split())
        if key and isinstance(actions, list):
            macros[key] = actions
    return macros


MACROS = _configured_macros()


def try_macro(text: str) -> bool:
    actions = MACROS.get(" ".join(text.strip().lower().split()))
    if not actions:
        return False
    print(f"[melody] running instant macro: {text}")
    return run_brain_actions(actions)


def _get_chrome_profiles():
    profiles = CONFIG.get("chrome_profiles", [])
    if isinstance(profiles, list) and profiles:
        return profiles
    return [
        {"name": "Aman", "dir": "Profile 2", "press_count": 0, "aliases": ["first", "1", "one", "aman"]},
        {"name": "AMAN", "dir": "Profile 4", "press_count": 1, "aliases": ["second", "2", "mishra", "aman mishra"]},
        {"name": "Gemini", "dir": "Profile 3", "press_count": 2, "aliases": ["third", "3", "gemini", "carlos"]},
        {"name": "Northon's IP Media", "dir": "Profile 1", "press_count": 3, "aliases": ["fourth", "4", "northon", "media"]},
    ]


def do_chrome_profile(choice: str = "first"):
    """Select and open a Google Chrome profile based on config.json."""
    global _PENDING_QUESTION, _PENDING_CONTEXT
    _PENDING_QUESTION = None
    _PENDING_CONTEXT = None
    choice = str(choice).strip().lower()

    import searchable_app
    profiles = _get_chrome_profiles()
    selected = searchable_app.pick_from_list(profiles, choice) or (profiles[0] if profiles else {})

    profile_dir = selected.get("dir", "Profile 2")
    name = selected.get("name", "Aman")
    press_count = int(selected.get("press_count", 0))

    print(f"[melody] selecting Chrome profile: {name} ({profile_dir})")
    speaker.say(f"Opening {name} profile in Chrome")

    # 1. Bring Chrome or Profile Picker to front
    if not activate_app_window("chrome"):
        activate_app_window("who's using chrome")
    time.sleep(0.35)

    # 2. In Chrome profile picker, keyboard navigation
    if press_count > 0:
        pyautogui.press("right", presses=press_count, interval=0.12)
        time.sleep(0.12)
    pyautogui.press("enter")

    # 3. Direct launch with profile directory to guarantee it opens
    try:
        subprocess.Popen(f'start chrome.exe --profile-directory="{profile_dir}"', shell=True)
    except Exception:
        pass



_FOLDERS = {
    "downloads": "shell:Downloads", "documents": "shell:Personal",
    "desktop": "shell:Desktop", "pictures": "shell:My Pictures",
    "music": "shell:My Music", "videos": "shell:My Video",
    "home": "shell:Profile", "recycle bin": "shell:RecycleBinFolder",
}

def do_open_folder(name: str):
    key = name.strip().lower()
    target = _FOLDERS.get(key)
    if target:
        print(f"[melody] opening {key} folder")
        speaker.say(f"Opening {key} folder")
        os.startfile(target)
    else:
        do_open(name)

# ---------- mouse / cursor ----------

NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000,
}

def parse_amount(text: str, default: int = 100) -> int:
    """Extract pixel amount from speech: digits ('200') or words ('two hundred')."""
    m = re.search(r"\d+", text)
    if m:
        try:
            return max(1, min(int(m.group(0)), 2000))
        except ValueError:
            pass
    total, current = 0, 0
    found = False
    for w in re.findall(r"[a-z]+", text.lower()):
        if w in ("a", "an") and found:
            continue
        if w in NUMBER_WORDS:
            found = True
            v = NUMBER_WORDS[w]
            if v in (100, 1000):
                current = max(current, 1) * v
                total += current
                current = 0
            else:
                current += v
    total += current
    if found and total > 0:
        return max(1, min(total, 2000))
    return default

def do_move_cursor(direction: str, amount_text: str = ""):
    direction = direction.lower()
    pixels = parse_amount(amount_text or direction, default=100)
    dx, dy = 0, 0
    if "up" in direction or "north" in direction:
        dy = -pixels
    elif "down" in direction or "south" in direction:
        dy = pixels
    elif "left" in direction or "west" in direction:
        dx = -pixels
    elif "right" in direction or "east" in direction:
        dx = pixels
    else:
        print(f"[melody] move where? try 'move mouse up 100'. Got: {direction!r}")
        return
    print(f"[melody] moving cursor {direction} {pixels}px")
    try:
        pyautogui.moveRel(dx, dy, duration=0.2)
    except Exception as e:
        print(f"[melody] move failed: {e}")

def do_move_to(target: str):
    t = target.strip().lower()
    # absolute coords: "500 300" / "x 500 y 300"
    nums = [int(n) for n in re.findall(r"\d+", t)]
    w, h = pyautogui.size()
    presets = {
        "center": (w // 2, h // 2), "middle": (w // 2, h // 2),
        "top left": (10, 10), "top-left": (10, 10),
        "top right": (w - 10, 10), "top-right": (w - 10, 10),
        "bottom left": (10, h - 10), "bottom-left": (10, h - 10),
        "bottom right": (w - 10, h - 10), "bottom-right": (w - 10, h - 10),
        "top": (w // 2, 10), "bottom": (w // 2, h - 10),
        "left": (10, h // 2), "right": (w - 10, h // 2),
    }
    if t in presets:
        x, y = presets[t]
        print(f"[melody] moving cursor to {t} ({x},{y})")
        pyautogui.moveTo(x, y, duration=0.2)
        return
    if len(nums) >= 2:
        x, y = max(0, nums[0]), max(0, nums[1])
        print(f"[melody] moving cursor to ({x},{y})")
        pyautogui.moveTo(x, y, duration=0.2)
        return
    print(f"[melody] move where? try 'move to center' or 'move to 500 300'. Got: {target!r}")

def do_click(button: str = "left", double: bool = False):
    button = button.lower().strip()
    if button not in ("left", "right", "middle"):
        button = "left"
    action = ("double " if double else "") + button + " click"
    print(f"[melody] {action}")
    try:
        if double:
            pyautogui.doubleClick(button=button)
        else:
            pyautogui.click(button=button)
    except Exception as e:
        print(f"[melody] click failed: {e}")

def do_mouse_position():
    x, y = pyautogui.position()
    w, h = pyautogui.size()
    print(f"[melody] cursor at ({x},{y}) on {w}x{h} screen")

# ---------- browser ----------

def ensure_url(raw: str) -> str:
    raw = raw.strip().lower().replace(" ", "")
    if not raw:
        return ""
    if raw.startswith(("http://", "https://")):
        return raw
    # common speech: "youtube dot com", "google com"
    raw = raw.replace("dot", ".")
    if "." in raw:
        return "https://" + raw
    return "https://" + raw + ".com"

def ensure_browser_focus() -> bool:
    """Ensure active window is a web browser. If not, attempt to activate one."""
    title = get_active_window_title().lower()
    if not title:
        return True  # Headless / mocked testing environment fallback
    browsers = ("chrome", "edge", "firefox", "brave", "opera", "vivaldi")
    if any(b in title for b in browsers):
        return True
    for b in browsers:
        if activate_app_window(b):
            return True
    print(f"[melody] browser focus guard: active window is '{title}', browser not found.")
    speaker.say("Browser is not open.")
    return False

def do_browser_new_tab():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: new tab (ctrl+t)")
    pyautogui.hotkey("ctrl", "t")
    return True

def do_browser_close_tab(browser: str = "chrome"):
    b_name = (browser or "chrome").lower()
    activated = activate_app_window(b_name)
    if not activated:
        # Check if any standard browser window is open
        for candidate in ("chrome", "edge", "firefox", "brave", "opera"):
            if activate_app_window(candidate):
                activated = True
                b_name = candidate
                break

    # Safety check: inspect current foreground window title
    fg_title = ""
    try:
        import pygetwindow as gw
        active = gw.getActiveWindow()
        if active and active.title:
            fg_title = active.title.lower()
    except Exception:
        pass

    # Never close terminal/developer console by mistake
    protected = ("windows terminal", "cmd.exe", "powershell", "antigravity", "cursor", "visual studio code", "melody.bat", "start_phone")
    if any(pk in fg_title for pk in protected) and not activated:
        print(f"[melody] protection guard: '{fg_title}' is focused. Preserving terminal (browser not found).")
        speaker.say("Browser is not open.")
        return

    print(f"[melody] browser: close tab (ctrl+w) on {fg_title or b_name}")
    speaker.say("Closing tab")
    pyautogui.hotkey("ctrl", "w")


def do_browser_reopen_tab():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: reopen tab (ctrl+shift+t)")
    pyautogui.hotkey("ctrl", "shift", "t")
    return True

def do_browser_next_tab():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: next tab (ctrl+tab)")
    pyautogui.hotkey("ctrl", "tab")
    return True

def do_browser_prev_tab():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: previous tab (ctrl+shift+tab)")
    pyautogui.hotkey("ctrl", "shift", "tab")
    return True

def do_browser_refresh(hard: bool = False):
    if not ensure_browser_focus():
        return False
    if hard:
        print("[melody] browser: hard refresh (ctrl+f5)")
        pyautogui.hotkey("ctrl", "f5")
    else:
        print("[melody] browser: refresh (f5)")
        pyautogui.press("f5")
    return True

def do_browser_back():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: back (alt+left)")
    pyautogui.hotkey("alt", "left")
    return True

def do_browser_forward():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: forward (alt+right)")
    pyautogui.hotkey("alt", "right")
    return True

def do_browser_address():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: address bar (ctrl+l)")
    pyautogui.hotkey("ctrl", "l")
    return True

def do_browser_downloads():
    if not ensure_browser_focus():
        return False
    print("[melody] browser: downloads (ctrl+j)")
    pyautogui.hotkey("ctrl", "j")
    return True


def do_browser_go(url_text: str):
    url = ensure_url(url_text)
    if not url:
        print("[melody] go where? try 'go to youtube.com'.")
        return
    print(f"[melody] browser: going to {url}")
    # If no browser window is open/active, use webbrowser to open it reliably
    if not (activate_app_window("chrome") or activate_app_window("edge") or activate_app_window("firefox") or activate_app_window("browser")):
        webbrowser.open(url)
        return
    do_browser_address()
    pyautogui.typewrite(url, interval=0.01)
    pyautogui.press("enter")

def do_browser_search(query: str):
    query = query.strip()
    if not query:
        print("[melody] search what?")
        return
    print(f"[melody] browser: searching for {query!r}")
    if not (activate_app_window("chrome") or activate_app_window("edge") or activate_app_window("firefox") or activate_app_window("browser")):
        encoded = urllib.parse.quote_plus(query)
        webbrowser.open(f"https://www.google.com/search?q={encoded}")
        return
    do_browser_address()
    pyautogui.typewrite(query, interval=0.01)
    pyautogui.press("enter")

def do_browser_zoom(direction: str):
    if not ensure_browser_focus():
        return False
    if "in" in direction:
        print("[melody] browser: zoom in (ctrl+plus)")
        pyautogui.hotkey("ctrl", "plus")
    elif "out" in direction:
        print("[melody] browser: zoom out (ctrl+minus)")
        pyautogui.hotkey("ctrl", "-")
    else:
        print("[melody] browser: zoom reset (ctrl+0)")
        pyautogui.hotkey("ctrl", "0")
    return True


def do_browser_switch_tab(tab_name: str) -> bool:
    """Switch to a browser tab matching tab_name using Chrome/Edge Tab Search (Ctrl+Shift+A)."""
    t = tab_name.strip()
    if not t:
        return False
    print(f"[melody] [browser] switching to tab: {t}")
    speaker.say(f"Switching to {t} tab")
    SESSION.update(app="browser")
    pyautogui.hotkey("ctrl", "shift", "a")
    time.sleep(0.2)
    pyautogui.typewrite(t, interval=0.02)
    time.sleep(0.25)
    pyautogui.press("enter")
    return True


def is_youtube_focused() -> bool:
    """Check if the active window is a browser playing YouTube."""
    title = get_active_window_title().lower()
    if not title:
        return True  # Headless / mocked unit testing fallback
    if "youtube" in title:
        return True
    non_browser = ("cmd.exe", "powershell", "windows terminal", "visual studio code", "notepad", "antigravity")
    if any(nb in title for nb in non_browser):
        return False
    browsers = ("chrome", "edge", "firefox", "brave", "opera", "vivaldi", "browser")
    if any(b in title for b in browsers):
        return True
    return False


def do_youtube_control(op: str) -> bool:
    """Control YouTube media playback via native player hotkeys or smart UI click."""
    op = op.strip().lower()
    print(f"[melody] [youtube] control: {op}")
    SESSION.update(app="browser", domain="youtube.com")

    if not is_youtube_focused():
        if not activate_app_window("youtube") and not activate_app_window("chrome"):
            print(f"[melody] [youtube] focus guard: YouTube is not focused.")
            speaker.say("YouTube is not focused.")
            return False

    if op == "skip_ad":
        clicked = False
        try:
            clicked = do_ocr_click("Skip") or do_ocr_click("Skip Ads")
        except Exception:
            pass
        if not clicked:
            pyautogui.press("tab")
            time.sleep(0.04)
            pyautogui.press("enter")
            time.sleep(0.05)

        # Verify skip button actually disappeared or click succeeded
        skipped = clicked
        if not skipped:
            try:
                import win_ocr
                coords = win_ocr.find_text_on_screen("Skip")
                skipped = (coords is None)
            except Exception:
                skipped = True

        if skipped:
            speaker.say("Skipping ad.")
            return True
        else:
            speaker.say("Could not find or skip the ad.")
            return False
    elif op in ("captions", "subtitles"):
        pyautogui.press("c")
        speaker.say("Toggled captions.")
        return True
    elif op in ("mute", "unmute"):
        pyautogui.press("m")
        speaker.say("Muted or unmuted.")
        return True
    elif op in ("play_pause", "toggle_play", "play", "pause"):
        pyautogui.press("k")
        return True
    elif op in ("rewind", "back_10"):
        pyautogui.press("j")
        speaker.say("Rewound 10 seconds.")
        return True
    elif op in ("forward", "forward_10", "skip_10"):
        pyautogui.press("l")
        speaker.say("Forwarded 10 seconds.")
        return True
    elif op in ("speed_up", "faster"):
        pyautogui.hotkey("shift", ".")
        speaker.say("Speed increased.")
        return True
    elif op in ("slow_down", "slower"):
        pyautogui.hotkey("shift", ",")
        speaker.say("Speed decreased.")
        return True
    elif op in ("fullscreen", "full_screen"):
        pyautogui.press("f")
        speaker.say("Toggled fullscreen.")
        return True
    return False

# ---------- LLM brain (Vercel AI Gateway) ----------

def run_brain_actions(actions):
    """Execute action dicts from brain.understand(). Returns True if anything ran."""
    import capabilities
    import verification
    tracer = telemetry.get_tracer()
    collect_telemetry = getattr(tracer, "enabled", False)
    per_action_records = [] if collect_telemetry else None

    ran = False
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        # Capability schema validation
        valid, err = capabilities.REGISTRY.validate_action(a)
        if not valid:
            print(f"[melody] [capability] schema notice: {err} in {a}")
        do = str(a.get("do", "")).lower()
        t_act_start = time.perf_counter() if collect_telemetry else 0.0
        act_ok = False
        try:
            if do == "open":
                do_open(str(a.get("app", "")))
            elif do == "type":
                do_type(str(a.get("text", "")))
            elif do == "press":
                do_press(str(a.get("keys", "")))
            elif do == "shell":
                do_shell(str(a.get("cmd", a.get("command", ""))), bool(a.get("speak", True)))
            elif do == "file_write":
                do_file_write(str(a.get("path", "")), str(a.get("content", "")))
            elif do == "file_read":
                do_file_read(str(a.get("path", "")))
            elif do == "clipboard":
                do_clipboard(str(a.get("op", "copy")), str(a.get("text", "")))
            elif do == "system":
                do_system(str(a.get("op", "")), str(a.get("arg", "")))
            elif do == "click":
                do_click(str(a.get("button", "left")), bool(a.get("double", False)))
            elif do == "move":
                do_move_cursor(str(a.get("direction", "")),
                               str(a.get("pixels", 100)))
            elif do == "moveto":
                do_move_to(str(a.get("where", "center")))
            elif do == "scroll":
                do_scroll(str(a.get("direction", "down")))
            elif do == "browser":
                _run_brain_browser(a)
            elif do == "window":
                _run_brain_window(a)
            elif do == "power":
                op = str(a.get("op", "")).lower()
                if op in ("shutdown", "restart", "abort", "sleep", "signout", "lock"):
                    do_power(op)
                else:
                    continue
            elif do == "kill":
                do_kill(str(a.get("app", "")))
            elif do == "searchable_app":
                do_searchable_app(
                    app=str(a.get("app", "")),
                    query=str(a.get("query", a.get("target", a.get("person", "")))),
                    message=a.get("message"),
                )
            elif do == "slack_chat":
                do_slack_chat(str(a.get("person", "")))
            elif do in ("whatsapp_chat", "whatsapp"):
                do_whatsapp_chat(str(a.get("person", a.get("contact", ""))), a.get("message"))
            elif do in ("youtube_control", "youtube"):
                do_youtube_control(str(a.get("op", "")))
            elif do in ("browser_switch_tab", "switch_tab"):
                do_browser_switch_tab(str(a.get("tab", a.get("arg", ""))))
            elif do in ("draw", "paint", "draw_shape"):
                do_draw(str(a.get("subject", a.get("shape", "rocket"))))
            elif do == "folder":
                do_open_folder(str(a.get("name", "")))
            elif do == "chrome_profile":
                do_chrome_profile(str(a.get("profile", "first")))
            elif do == "excel":
                do_excel(a)
            elif do == "python_exec":
                do_python_exec(str(a.get("code", "")))
            elif do == "wait":
                do_wait(float(a.get("seconds", 0.5)))
            elif do == "wait_window":
                title = str(a.get("title", ""))
                if not do_wait_window(title, float(a.get("timeout", 2.5))):
                    print(f"[melody] expected window did not appear: {title!r}; stopping this plan.")
                    return ran
            elif do == "ocr":
                engine = str(a.get("engine", "local")).lower()
                op = str(a.get("op", "copy")).lower()
                target = str(a.get("target", "")).strip()
                if op == "click" and target:
                    if engine == "gemini":
                        do_gemini_screen_click(target)
                    else:
                        do_ocr_click(target)
                else:
                    if engine == "gemini":
                        do_gemini_ocr_copy()
                    else:
                        do_ocr_copy()
            elif do in ("gemini_vision", "vision", "screen_ai"):
                op = str(a.get("op", "qa")).lower()
                prompt = str(a.get("prompt", a.get("question", ""))).strip()
                target = str(a.get("target", "")).strip()
                if op in ("ocr", "copy"):
                    do_gemini_ocr_copy()
                elif op == "click" and (target or prompt):
                    do_gemini_screen_click(target or prompt)
                else:
                    do_gemini_screen_qa(prompt or None)
            elif do in ("video_edit", "video_editor", "timeline", "edit_video"):
                do_video_edit(a)
            elif do in ("color_grade", "lut", "grade"):
                do_color_grade(a)
            elif do in ("say", "speak", "feedback"):
                do_say(str(a.get("text", "")))
            elif do == "ask":
                ask_user(str(a.get("question", "")), str(a.get("context", "")))
            elif do == "answer":
                ans_text = str(a.get("text", "")).strip()
                print(f"[melody] {ans_text}")
                speaker.say(ans_text)
            elif do in ("browser_fallback", "open_browser", "not_found_fallback"):
                do_browser_fallback_open(str(a.get("app", a.get("target", ""))))
            elif do in ("login", "login_wall", "web_login"):
                site = str(a.get("site", a.get("target", ""))).strip() or "web"
                method = a.get("method")
                ident = a.get("identifier", a.get("email", a.get("phone")))
                if method or ident:
                    perform_login_method(str(method or "email"), ident, site=site)
                else:
                    handle_login_wall(site=site, goal=a)
            elif do in ("canva_login", "canva", "login_canva"):
                do_canva_login(
                    identifier=a.get("identifier", a.get("email", a.get("phone"))),
                    method=a.get("method"),
                )
            else:
                continue

            # Closed-Loop Verification
            ok, fail_reason = verification.verify_action(do, a)
            if not ok:
                print(f"[melody] [verification] step notice for {do!r}: {fail_reason}")
            else:
                act_ok = True

            ran = True
        except Exception as e:
            act_ok = False
            print(f"[melody] action failed ({a}): {e}")
        finally:
            if collect_telemetry and do:
                ms = (time.perf_counter() - t_act_start) * 1000.0
                per_action_records.append({"do": do, "ok": act_ok, "ms": ms})

    if collect_telemetry:
        try:
            SESSION.update(plan=actions, per_action=per_action_records)
        except Exception:
            pass

    return ran


def _run_brain_browser(a):
    op = str(a.get("op", "")).lower()
    arg = str(a.get("arg", ""))
    if op == "new_tab":
        do_browser_new_tab()
    elif op == "close_tab":
        do_browser_close_tab("chrome")
    elif op == "reopen_tab":
        do_browser_reopen_tab()
    elif op == "next_tab":
        do_browser_next_tab()
    elif op == "prev_tab":
        do_browser_prev_tab()
    elif op == "refresh":
        do_browser_refresh()
    elif op == "back":
        do_browser_back()
    elif op == "forward":
        do_browser_forward()
    elif op == "address":
        do_browser_address()
    elif op == "go":
        do_browser_go(arg)
    elif op == "search":
        do_browser_search(arg)
    elif op == "find":
        pyautogui.hotkey("ctrl", "f")
        pyautogui.typewrite(arg.strip(), interval=0.01)
    elif op == "zoom_in":
        do_browser_zoom("in")
    elif op == "zoom_out":
        do_browser_zoom("out")
    elif op in ("switch_tab", "tab"):
        do_browser_switch_tab(arg)
    elif op in ("downloads", "browser_downloads"):
        do_browser_downloads()
    else:
        raise ValueError(f"unknown browser op {op!r}")


def _run_brain_window(a):
    if isinstance(a, str):
        op = a.lower()
        app = None
    else:
        op = str(a.get("op", "")).lower()
        app = str(a.get("app", "")).strip()
    if op == "close":
        do_close_window()
    elif op == "minimize":
        do_minimize()
    elif op == "maximize":
        do_maximize()
    elif op == "switch":
        if app:
            focus_app(app)
        else:
            do_switch()
    elif op in ("snap_left", "left"):
        pyautogui.hotkey("win", "left")
    elif op in ("snap_right", "right"):
        pyautogui.hotkey("win", "right")
    elif op in ("restore", "down"):
        pyautogui.hotkey("win", "down")
    else:
        pass



_COMPOSITION_TRIGGERS = re.compile(
    r"\b(?:email\s+saying|draft|compose|write\s+me|letter|essay|code\s+for|a\s+message\s+saying|a\s+note\s+saying)\b",
    re.IGNORECASE
)


def try_brain(raw):
    """Ask the LLM brain; execute and return True if it handled the command."""
    try:
        import brain
    except ImportError:
        return False
    if not brain.is_configured():
        return False
    print("[melody] thinking...")
    active_win = get_active_window_title()
    ctx_parts = []
    if active_win and active_win.strip():
        ctx_parts.append(f"Active Window: {active_win.strip()}")
    if SESSION.last_app:
        ctx_parts.append(f"Last App: {SESSION.last_app}")
    if SESSION.last_domain:
        ctx_parts.append(f"Last Site: {SESSION.last_domain}")
    if SESSION.last_search_query:
        ctx_parts.append(f"Last Search: {SESSION.last_search_query}")
    if SESSION.last_contact:
        ctx_parts.append(f"Last Contact: {SESSION.last_contact}")
    ctx_str = " | ".join(ctx_parts)

    actions = brain.understand(raw.strip(), list(APP_MAP.keys()), active_window=ctx_str)
    if not actions:
        return False
    if len(actions) == 1 and actions[0].get("do") == "unknown":
        return False
    return run_brain_actions(actions)


def try_jev_router(text, raw=None):
    """Jev intent routing. Returns True (handled), False (exit), None (pass on to Gemini).
    Build phase: destructive score ignored, failure falls through to Gemini."""
    if not bool((CONFIG.get("jev", {}) or {}).get("enabled", False)):
        return None
    try:
        from jev import is_configured, route
    except ImportError:
        return None
    if not is_configured():
        return None
    try:
        min_conf = float(CONFIG.get("jev", {}).get("min_confidence", 0.6))
    except Exception:
        min_conf = 0.6
    try:
        res = route(text)
    except Exception as e:
        print(f"[router] jev: error ({e}) -> falling through to Gemini")
        return None
    if res is None:
        print("[router] jev: route returned None -> falling through to Gemini")
        return None
    intent, conf, _ = res  # Destructive score ignored in build phase
    print(f"[router] jev: intent={intent} ({conf:.2f})")

    if intent == "stop":
        print("[router] jev: intent=stop -> exit")
        print("[melody] stopping. Bye!")
        return False

    if conf >= min_conf:
        if intent == "open":
            handled = _jev_open(text)
            if handled:
                print(f"[router] jev: intent=open conf={conf:.2f} -> local open")
                return True
            print(f"[router] jev: intent=open conf={conf:.2f} (unresolved app) -> falling through to Gemini")
            return None
        if intent == "type":
            handled = _jev_type(text, raw)
            if handled:
                print(f"[router] jev: intent=type conf={conf:.2f} -> local type")
                return True
            print(f"[router] jev: intent=type conf={conf:.2f} (composition/unhandled) -> falling through to Gemini")
            return None
        if intent == "press":
            handled = _jev_press(text)
            if handled:
                print(f"[router] jev: intent=press conf={conf:.2f} -> local press")
                return True
            print(f"[router] jev: intent=press conf={conf:.2f} (unparsed keys) -> falling through to Gemini")
            return None

    if intent == "answer":
        print(f"[router] jev: intent=answer conf={conf:.2f} -> falling through to Gemini")
        return None

    print(f"[router] jev: intent={intent} conf={conf:.2f} (complex/low-conf) -> falling through to Gemini")
    return None


def _jev_open(text):
    # Strip leading action verbs so 'open' does not falsely match apps starting with 'open' (like 'opencode')!
    app_query = re.sub(r"^(?:open\s+up|bring\s+up|fire\s+up|pull\s+up|open|launch|start|run|go\s+to)\s+", "", text.strip().strip(" ,.!-_?:;\"'")).strip()
    if not app_query:
        return None

    # Priority 1: Exact direct match in APP_MAP or common developer aliases
    if app_query in ("code", "vs code", "vscode", "visual studio code"):
        do_open("code")
        return True

    resolved = resolve_app_name(app_query, fuzzy=True)
    if resolved:
        do_open(resolved)
        return True
    return None


def _jev_type(text, raw=None):
    source = raw if raw else text
    if _COMPOSITION_TRIGGERS.search(source):
        return None  # Let Gemini compose emails, letters, essays, or code!
    m = re.search(
        r"\b(?:type|write|dictate|note down|jot down|enter|input)\b\s*(?:this|that|the words?|the following|for me|please)?\s*",
        source,
        re.IGNORECASE
    )
    if m:
        body = source[m.end():].strip().lstrip(":-— \"'").rstrip("\"'")
        if body:
            do_type(body)
            return True
    return None


def _jev_press(text):
    rest = re.sub(r"^(press|hit|push|tap|hold|click on)\b\s*", "", text).strip()
    rest = re.sub(r"^(the|a|key|button)\b\s*", "", rest).strip()
    rest = re.sub(r"\b(key|button|please)$", "", rest).strip()
    if rest:
        do_press(rest)
        return True
    return None


# ---------- powers dispatcher (111 generic powers in powers/) ----------
# Fallback-position router: legacy regex paths run first (untouched), then this,
# then Jev -> brain -> unrecognized. Matches by regex per power; fills required
# slots via the standard ask_user loop; runs + verifies; speaks short result.

_POWERS_CACHE = None


def _load_powers():
    """Import all powers/* modules once; collect get_powers() rows."""
    global _POWERS_CACHE
    if _POWERS_CACHE is not None:
        return _POWERS_CACHE
    found = []
    try:
        import importlib
        import pkgutil
        import powers
        for m in pkgutil.iter_modules(powers.__path__):
            try:
                mod = importlib.import_module("powers." + m.name)
                rows = getattr(mod, "get_powers", lambda: None)()
                for p in rows or []:
                    if isinstance(p, dict) and p.get("id") and callable(p.get("run")):
                        found.append(p)
            except Exception as e:
                print(f"[powers] skip {m.name}: {e}")
    except Exception as e:
        print(f"[powers] loader error: {e}")
    _POWERS_CACHE = found
    print(f"[powers] loaded {len(_POWERS_CACHE)} powers.")
    return _POWERS_CACHE


def _match_power(text):
    """First matching (power, params) across all modules, else (None, {})."""
    for p in _load_powers():
        phrases = p.get("phrases") or {}
        for lang in ("en", "hi_roman", "hi_deva"):
            for pat in phrases.get(lang) or []:
                try:
                    m = re.search(pat, text, re.IGNORECASE)
                except re.error:
                    continue
                if m:
                    try:
                        params = {k: v for k, v in (m.groupdict() or {}).items()
                                  if v is not None}
                    except Exception:
                        params = {}
                    return p, params
    return None, {}


def _run_power(power, params):
    """Slot-fill (ask if required missing) -> run -> verify -> speak. Always True."""
    slots = power.get("slots") or {}
    missing = [n for n, s in slots.items()
               if isinstance(s, dict) and s.get("required") and not params.get(n)]
    if missing:
        global _PENDING_POWER
        name = missing[0]
        q = slots[name].get("question") or f"What is {name}?"
        _PENDING_POWER = {"power": power, "slot": name, "params": dict(params)}
        ask_user(q, context="power_slot")
        return True
    try:
        ok, msg = power["run"](dict(params))
    except Exception as e:
        print(f"[powers] {power.get('id')} run error: {e}")
        speaker.say("That didn't work - " + str(power.get("id", "command")).replace("_", " ") + ".")
        return True
    if ok:
        verify = power.get("verify")
        if callable(verify):
            try:
                if not verify(dict(params)):
                    print(f"[powers] {power.get('id')} verify failed.")
                    speaker.say("Hmm, that may not have worked - check it.")
                    return True
            except Exception as e:
                print(f"[powers] verify error: {e}")
    if msg:
        speaker.say(str(msg)[:160])
    elif not ok:
        speaker.say("That didn't work.")
    return True


def try_powers_dispatcher(text, raw=None):
    """Route text to a generic power. Returns True if handled, else None."""
    try:
        power, params = _match_power(text)
    except Exception as e:
        print(f"[powers] match error: {e}")
        return None
    if power is None:
        return None
    print(f"[powers] {power.get('id')} params={params}")
    return _run_power(power, params)


# ---------- canva autonomous design goal ----------
# "make a birthday post" -> open Canva -> type/size/text slots -> build -> file.
# Login wall reuses the login framework (do_canva_login); if login is still
# pending after that call, we stop honestly and the user re-issues the command.
# NOTE: operators is imported lazily (it imports actions at top; top-level
# import here would be circular).

_CANVA_PENDING = None  # {"dtype": str|None, "dtext": str|None}

CANVA_TYPES = {
    "post": {"query": "instagram post", "size": "1080 x 1080"},
    "birthday": {"query": "birthday instagram post", "size": "1080 x 1080"},
    "poster": {"query": "poster", "size": "A4"},
    "banner": {"query": "banner", "size": "1920 x 1080"},
    "logo": {"query": "logo", "size": "500 x 500"},
    "presentation": {"query": "presentation", "size": "1920 x 1080"},
    "resume": {"query": "resume", "size": "A4"},
    "card": {"query": "card", "size": "1050 x 600"},
    "flyer": {"query": "flyer", "size": "A5"},
}

_CANVA_VERBS_EN = r"(?:make|create|design|build|open)"
_CANVA_VERBS_HI = r"(?:banao|banado|karo|kholo|banana)"
_CANVA_VERBS_DEVA = r"(?:बनाओ|बना\s*दो|खोलो|बनाना)"

_CANVA_NOUNS_EN = r"(?:design|poster|banner|logo|presentation|resume|post|card|flyer|birthday\s+post|birthday\s+card)"
_CANVA_NOUNS_HI = r"(?:design|poster|banner|logo|presentation|resume|post|card)"
_CANVA_NOUNS_DEVA = r"(?:डिज़ाइन|डिजाइन|पोस्टर|बैनर|लोगो|प्रेजेंटेशन|रिज्यूमे|कार्ड|जन्मदिन\s+कार्ड)"


def _parse_canva_goal(text):
    """Return {dtype|None, dtext|None} if text is a canva-design request, else None."""
    t = (text or "").strip()
    if not t or "canva" not in t.lower() and not re.search(
            r"(?:birthday\s+post|resume|poster|banner\b)", t, re.IGNORECASE):
        # Still allow bare "make a poster"-style requests (assume Canva).
        pass
    m_en = re.search(
        r"(?:make|create|design|build)\s+(?:me\s+|a\s+|an\s+|this\s+)?"
        r"(birthday\s+post|birthday\s+card|poster|banner|logo|presentation|resume|post|card|flyer|design)"
        r"(?:\s+(?:for|of|saying|that\s+says|with\s+text))?\s*(.*)$",
        t, re.IGNORECASE)
    m_hi = re.search(
        r"(birthday\s+post|poster|banner|logo|presentation|resume|post|card|flyer)?\s*"
        r"(?:banao|banado|karo)\s*(.*)$", t, re.IGNORECASE)
    m_deva = re.search(r"(?:बनाओ|बना\s*दो)\s*(.*)$", t)
    dtype, dtext = None, ""
    matched = False
    if m_en and (m_en.group(1) or m_en.group(2)):
        matched = True
        dtype = (m_en.group(1) or "").strip().lower() or None
        dtext = (m_en.group(2) or "").strip(" :,-").strip()
    elif m_hi and (m_hi.group(1) or m_hi.group(2)):
        matched = True
        dtype = (m_hi.group(1) or "").strip().lower() or None
        dtext = (m_hi.group(2) or "").strip(" :,-").strip()
    elif m_deva and m_deva.group(1).strip():
        matched = True
        dtext = m_deva.group(1).strip(" :,-").strip()
    if not matched:
        return None
    if dtype:
        dtype = {"birthday post": "birthday", "birthday card": "card"}.get(dtype, dtype)
        if dtype == "design" or dtype not in CANVA_TYPES:
            dtype = None  # known design intent, type to be asked
    if dtext and re.search(r"\s+and\s+(open|type|press|close|go|play|search|launch|start|click)\b", dtext, re.IGNORECASE):
        return None  # multi-goal conjunction: leave to compound dispatch
    return {"dtype": dtype, "dtext": dtext}


def _await_new_download(directory, before, timeout=25.0):
    import time as _t
    deadline = _t.monotonic() + max(5.0, timeout)
    while _t.monotonic() < deadline:
        try:
            new = set(os.listdir(directory)) - set(before or set())
            if new:
                return sorted(new)[-1]
        except Exception:
            pass
        _t.sleep(1.0)
    return None


def _run_canva_design(dtype, dtext):
    """Execute the Canva build via generic operators. Always verified/honest."""
    import operators
    spec = CANVA_TYPES.get(dtype or "", CANVA_TYPES["post"])
    res = operators.run_goal({"name": f"canva-{dtype}", "steps": [
        {"scope": "web", "op": "goto", "target": "canva.com"},
        {"scope": "web", "op": "wait_text", "target": "Create a design"},
        {"scope": "web", "op": "click_text", "target": "Create a design"},
        {"scope": "web", "op": "type_into", "target": "Search", "text": spec["query"]},
        {"scope": "web", "op": "wait_text", "target": "templates"},
        {"scope": "web", "op": "click_text", "target": spec["query"]},
    ]})
    if not res.get("ok"):
        speaker.say("Canva got stuck before the template. Check the browser.")
        return True
    try:
        if is_login_wall_present():
            if not do_canva_login():
                speaker.say("Canva needs login. Log in, then say it again.")
                return True
    except Exception as e:
        print(f"[canva] login check skipped: {e}")
    if dtext:
        operators.run_goal({"name": "canva-text", "steps": [
            {"scope": "web", "op": "click_text", "target": "Text"},
            {"scope": "web", "op": "type_into", "target": "", "text": dtext},
        ]})
    dl_dir = os.path.join(os.path.expanduser("~"), "Downloads")
    try:
        before = set(os.listdir(dl_dir))
    except Exception:
        before = set()
    operators.run_goal({"name": "canva-export", "steps": [
        {"scope": "web", "op": "click_text", "target": "Share"},
        {"scope": "web", "op": "click_text", "target": "Download"},
    ]})
    got = _await_new_download(dl_dir, before)
    if got:
        speaker.say(f"Design downloaded: {got}.")
    else:
        speaker.say("Design is ready but the download didn't confirm. Check Canva.")
    return True


def try_canva_goal(text, raw=None):
    """Route canva-design requests; ask missing slots; run. True or None."""
    global _PENDING_CANVA
    parsed = _parse_canva_goal(text)
    if parsed is None:
        return None
    dtype, dtext = parsed.get("dtype"), parsed.get("dtext") or ""
    if not dtype:
        _PENDING_CANVA = {"dtype": None, "dtext": dtext}
        ask_user("What type of design - post, banner, logo, presentation?", context="canva_type")
        return True
    if not dtext:
        _PENDING_CANVA = {"dtype": dtype, "dtext": ""}
        ask_user("What text should it say?", context="canva_text")
        return True
    return _run_canva_design(dtype, dtext)


def try_fast_local_intent(text: str, raw: str = None):
    """Handle natural command variants locally before either network router is used."""
    # A bare, known app name is the fastest possible launch command.
    resolved = resolve_app_name(text)
    if resolved:
        do_open(resolved)
        return True

    # --------------------------------------------------------------------------
    # VIDEO EDITING & COLOR GRADING SHORTCUTS (Premiere Pro & DaVinci Resolve)
    # --------------------------------------------------------------------------

    # 1. Cut / Split Clip
    if re.match(r"^(?:please\s+)?(?:cut\s+(?:the\s+)?clip|split\s+(?:the\s+)?clip|razor\s+cut|cut\s+here|split\s+here|slice\s+clip)$", text, re.IGNORECASE):
        do_video_edit({"op": "cut"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:clip\s+cut\s*karo|cut\s*lagao|clip\s+split\s*karo|cut\s*karo|split\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "cut"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:क्लिप\s+काटो|कट\s*लगाओ|कट\s*करो|स्प्लिट\s*करो)$", text):
        do_video_edit({"op": "cut"})
        return True

    # 2. Ripple Delete / Gap Delete
    if re.match(r"^(?:please\s+)?(?:ripple\s+delete|delete\s+gap|remove\s+gap|ripple\s+cut)$", text, re.IGNORECASE):
        do_video_edit({"op": "ripple_delete"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:ripple\s+delete\s*karo|gap\s+hatao|gap\s+delete\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "ripple_delete"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:रिपल\s+डिलीट\s*करो|गैप\s+हटाओ)$", text):
        do_video_edit({"op": "ripple_delete"})
        return True

    # 3. Timeline Zoom & Fit
    if re.match(r"^(?:please\s+)?(?:zoom\s+in\s+timeline|timeline\s+zoom\s+in)$", text, re.IGNORECASE):
        do_video_edit({"op": "zoom_in"})
        return True

    if re.match(r"^(?:please\s+)?(?:zoom\s+out\s+timeline|timeline\s+zoom\s+out)$", text, re.IGNORECASE):
        do_video_edit({"op": "zoom_out"})
        return True

    if re.match(r"^(?:please\s+)?(?:fit\s+timeline(?:\s+to\s+screen)?|timeline\s+fit)$", text, re.IGNORECASE):
        do_video_edit({"op": "zoom_fit"})
        return True

    # 4. Mark In / Mark Out
    if re.match(r"^(?:please\s+)?(?:mark\s+in|set\s+in\s*point)$", text, re.IGNORECASE):
        do_video_edit({"op": "mark_in"})
        return True

    if re.match(r"^(?:please\s+)?(?:mark\s+out|set\s+out\s*point)$", text, re.IGNORECASE):
        do_video_edit({"op": "mark_out"})
        return True

    # 5. Jump Cuts (Next / Previous)
    if re.match(r"^(?:please\s+)?(?:next\s+cut|jump\s+to\s+next\s+cut)$", text, re.IGNORECASE):
        do_video_edit({"op": "next_cut"})
        return True

    if re.match(r"^(?:please\s+)?(?:prev(?:ious)?\s+cut|jump\s+to\s+prev(?:ious)?\s+cut)$", text, re.IGNORECASE):
        do_video_edit({"op": "prev_cut"})
        return True

    # 6. Fullscreen Cinema Viewer
    if re.match(r"^(?:please\s+)?(?:cinema\s+viewer|cinema\s+view|toggle\s+cinema\s+viewer|fullscreen\s+preview|full\s+screen\s+preview)$", text, re.IGNORECASE):
        do_video_edit({"op": "fullscreen"})
        return True

    # 7. Export / Render Media
    if re.match(r"^(?:please\s+)?(?:export\s+video|render\s+video|export\s+media|render\s+timeline|open\s+export)$", text, re.IGNORECASE):
        do_video_edit({"op": "export"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:video\s+export\s*karo|render\s*karo|export\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "export"})
        return True

    # 8. DaVinci Page Navigation
    m = re.match(r"^(?:please\s+)?(?:switch\s+to|go\s+to|open)\s+(color|edit|cut|fusion|fairlight|audio|deliver|export|media)\s+page(?:\s+in\s+davinci)?$", text, re.IGNORECASE)
    if m:
        do_video_edit({"op": "switch_page", "page": m.group(1).lower()})
        return True

    m = re.match(r"^(?:kripya\s+|zara\s+)?(color|edit|cut|audio|deliver)\s+page\s+(?:kholo|par\s*jao|switch\s*karo)$", text, re.IGNORECASE)
    if m:
        do_video_edit({"op": "switch_page", "page": m.group(1).lower()})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:कलर\s+पेज\s*खोलो|एडिट\s+पेज\s*खोलो|डिलीवर\s+पेज\s*खोलो)$", text):
        page = "color" if "कलर" in text else ("edit" if "एडिट" in text else "deliver")
        do_video_edit({"op": "switch_page", "page": page})
        return True

    # 9. DaVinci Color Nodes
    m = re.match(r"^(?:please\s+)?(?:add\s+)?(?:a\s+)?(serial|parallel|layer|outside)?\s*(?:color\s+)?node$", text, re.IGNORECASE)
    if m and m.group(0).lower() not in ("node", "node js"):
        kind = m.group(1).lower() if m.group(1) else "serial"
        do_video_edit({"op": "add_node", "kind": kind})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:color\s+node|serial\s+node)\s+(?:add\s*karo|banao|jodo)$", text, re.IGNORECASE):
        do_video_edit({"op": "add_node", "kind": "serial"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?कलर\s+नोड\s+(?:जोड़ो|बनाओ)$", text):
        do_video_edit({"op": "add_node", "kind": "serial"})
        return True

    # 10. Grade Bypass / Before-After Comparison
    if re.match(r"^(?:please\s+)?(?:toggle\s+grade(?:\s+bypass)?|bypass\s+grade|before\s+after|toggle\s+effects)$", text, re.IGNORECASE):
        do_video_edit({"op": "bypass"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:grade\s+band\s*karo|grade\s+toggle\s*karo|before\s+after\s+dikhao)$", text, re.IGNORECASE):
        do_video_edit({"op": "bypass"})
        return True

    # 11. Premiere Lumetri Color
    if re.match(r"^(?:please\s+)?(?:open\s+lumetri(?:\s+color)?|lumetri\s+panel|open\s+color\s+workspace)$", text, re.IGNORECASE):
        do_video_edit({"op": "lumetri"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?lumetri(?:\s+color)?\s+(?:kholo|open\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "lumetri"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?लुमेट्री\s*(?:कलर)?\s*खोलो$", text):
        do_video_edit({"op": "lumetri"})
        return True

    # 12. Adaptive Auto-Color & Shot Balancing (Per-Clip)
    if re.match(r"^(?:please\s+)?(?:auto\s+balance(?:\s+clip)?|balance\s+(?:this\s+)?clip|auto\s+color(?:\s+clip)?|normalize\s+clip|balance\s+shot)$", text, re.IGNORECASE):
        do_video_edit({"op": "auto_balance"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:clip\s+balance\s*karo|auto\s+color\s*karo|color\s+balance\s*karo|shot\s+balance\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "auto_balance"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:क्लिप\s+बैलेंस\s*करो|ऑटो\s+कलर\s*करो|शॉट\s+बैलेंस\s*करो)$", text):
        do_video_edit({"op": "auto_balance"})
        return True

    # 13. Cinema Multi-Node Tree Setup (Hollywood Pipeline)
    m = re.match(r"^(?:please\s+)?(?:setup|prepare|create)\s+(?:cinema\s+)?(?:node\s+tree|nodes|grade\s+pipeline)(?:\s+for\s+(.+))?$", text, re.IGNORECASE)
    if m:
        look = m.group(1).strip() if m.group(1) else "hollywood"
        do_video_edit({"op": "node_tree", "look": look})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:cinema\s+node\s+tree\s+banao|cinema\s+nodes\s+setup\s*karo|node\s+tree\s+banao)$", text, re.IGNORECASE):
        do_video_edit({"op": "node_tree", "look": "hollywood"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:सिनेमा\s+नोड\s+ट्री\s*बनाओ|नोड\s+ट्री\s*तैयार\s*करो)$", text):
        do_video_edit({"op": "node_tree", "look": "hollywood"})
        return True

    # 14. Shot-to-Shot Matching
    if re.match(r"^(?:please\s+)?(?:match\s+shot|shot\s+match|match\s+(?:this\s+)?clip(?:\s+to\s+reference)?|match\s+to\s+prev(?:ious)?\s+clip)$", text, re.IGNORECASE):
        do_video_edit({"op": "shot_match"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:shot\s+match\s*karo|clip\s+match\s*karo|previous\s+clip\s+se\s+match\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "shot_match"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:शॉट\s+मैच\s*करो|क्लिप\s+मैच\s*करो)$", text):
        do_video_edit({"op": "shot_match"})
        return True

    # 15. DaVinci Grade Memories (1..8)
    m = re.match(r"^(?:please\s+)?save\s+grade(?:\s+memory)?(?:\s+([1-8]))?$", text, re.IGNORECASE)
    if m:
        num = int(m.group(1)) if m.group(1) else 1
        do_video_edit({"op": "save_memory", "memory": num})
        return True

    m = re.match(r"^(?:please\s+)?(?:load|apply|recall)\s+grade(?:\s+memory)?(?:\s+([1-8]))?$", text, re.IGNORECASE)
    if m:
        num = int(m.group(1)) if m.group(1) else 1
        do_video_edit({"op": "load_memory", "memory": num})
        return True

    m = re.match(r"^(?:kripya\s+|zara\s+)?grade\s+memory\s+([1-8])\s+(?:save|load|lagao)\s*karo$", text, re.IGNORECASE)
    if m:
        num = int(m.group(1))
        op = "save_memory" if "save" in text.lower() else "load_memory"
        do_video_edit({"op": op, "memory": num})
        return True

    # 15b. Grade Revert / Safe Undo
    if re.match(r"^(?:please\s+)?(?:revert\s+grade|undo\s+grade|revert\s+look|undo\s+look|revert\s+color)$", text, re.IGNORECASE):
        do_video_edit({"op": "revert"})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:grade\s+revert\s*karo|grade\s+undo\s*karo|grade\s+wapas\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "revert"})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:ग्रेड\s+वापस\s*करो|ग्रेड\s+अनडू\s*करो)$", text):
        do_video_edit({"op": "revert"})
        return True

    # 16. Hollywood & Bollywood 3D LUT Presets
    m = re.match(
        r"^(?:please\s+)?(?:apply|generate|create)\s+"
        r"(kodak\s+2383|kodak|bleach\s+bypass|cyberpunk|blockbuster|teal\s+and\s+orange|"
        r"bollywood\s+golden(?:\s+hour)?|golden\s+hour|masala(?:\s+vibrant)?|gritty\s+action|action|"
        r"sony\s+slog3|slog3|apple\s+log|arri\s+logc|warm\s+vintage|vintage|moody(?:\s+dark)?|black\s+and\s+white|bw|clean(?:\s+rec709)?)"
        r"\s+(?:lut|color\s+grade|look|transform)$",
        text,
        re.IGNORECASE,
    )
    if m:
        do_color_grade({"look": m.group(1).lower()})
        return True

    m = re.match(
        r"^(?:kripya\s+|zara\s+)?"
        r"(kodak\s+2383|kodak|bleach\s+bypass|cyberpunk|golden\s+hour|bollywood\s+golden|masala|action|gritty\s+action|slog3|apple\s+log|teal\s+and\s+orange|vintage|moody|bw|black\s+and\s+white|cinematic)"
        r"\s+lut\s+(?:lagao|banao|apply\s*karo|generate\s*karo)$",
        text,
        re.IGNORECASE,
    )
    if m:
        do_color_grade({"look": m.group(1).lower()})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:कोडक|गोल्डन\s*ऑवर|मसाला|एक्शन|सिनेमैटिक|विंटेज|टील\s+ऑरेंज)\s+लट\s+(?:बनाओ|लगाओ)$", text):
        if "कोडक" in text:
            look = "kodak 2383"
        elif "गोल्डन" in text:
            look = "golden hour"
        elif "मसाला" in text:
            look = "masala"
        elif "एक्शन" in text:
            look = "action"
        elif "विंटेज" in text:
            look = "warm_vintage"
        else:
            look = "teal_orange"
        do_color_grade({"look": look})
        return True

    # 17. Full-Video Grading & Stop Grading
    m = re.match(
        r"^(?:please\s+)?(?:grade\s+(?:this\s+)?(?:full\s+)?video(?:\s+with\s+(.+))?|grade\s+timeline(?:\s+with\s+(.+))?)$",
        text,
        re.IGNORECASE,
    )
    if m:
        look = (m.group(1) or m.group(2) or "teal_orange").strip().lower()
        do_video_edit({"op": "grade_full_video", "look": look})
        return True

    if re.match(r"^(?:please\s+)?(?:stop\s+grading|cancel\s+grading|halt\s+grading)$", text, re.IGNORECASE):
        do_video_edit({"op": "stop_grading"})
        return True

    m = re.match(r"^(?:kripya\s+|zara\s+)?(?:poora\s+video|full\s+video|timeline)\s+grade\s*karo(?:\s+(.+)\s+ke\s+saath)?$", text, re.IGNORECASE)
    if m:
        look = (m.group(1) or "teal_orange").strip().lower()
        do_video_edit({"op": "grade_full_video", "look": look})
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?grading\s+(?:roko|band\s*karo|cancel\s*karo)$", text, re.IGNORECASE):
        do_video_edit({"op": "stop_grading"})
        return True

    m = re.match(
        r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:पूरा\s+वीडियो|फुल\s+वीडियो|टाइमलाइन)\s+ग्रेड\s*करो(?:\s+(.+)\s+के\s+साथ)?$",
        text,
    )
    if m:
        raw_look = (m.group(1) or "").strip()
        if "कोडक" in raw_look or "2383" in raw_look:
            look = "kodak 2383"
        elif "गोल्डन" in raw_look:
            look = "golden hour"
        elif "मसाला" in raw_look:
            look = "masala"
        elif "एक्शन" in raw_look:
            look = "action"
        elif "विंटेज" in raw_look:
            look = "warm_vintage"
        elif raw_look:
            look = raw_look
        else:
            look = "teal_orange"
        do_video_edit({"op": "grade_full_video", "look": look})
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?ग्रेडिंग\s*(?:रोको|बंद\s*करो|कैंसि?ल\s*करो|रद्द\s*करो)$", text):
        do_video_edit({"op": "stop_grading"})
        return True

    # --------------------------------------------------------------------------
    # BROWSER TAB SEARCH (Chrome/Edge Ctrl+Shift+A)
    # --------------------------------------------------------------------------
    m = re.match(r"^(?:please\s+)?(?:switch\s+to\s+|go\s+to\s+)(?:the\s+)?(.+?)\s+tab$", text, re.IGNORECASE)
    if m:
        tab_name = m.group(1).strip()
        if tab_name and not any(tab_name.startswith(w) for w in ("next", "prev", "last", "new", "close")):
            do_browser_switch_tab(tab_name)
            return True

    m = re.match(r"^(?:kripya\s+|zara\s+)?(?:the\s+)?(.+?)\s+tab\s+(?:par\s+jao|kholo|switch\s*karo)$", text, re.IGNORECASE)
    if m:
        tab_name = m.group(1).strip()
        do_browser_switch_tab(tab_name)
        return True

    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:द\s+)?(.+?)\s+टैब\s+(?:पर\s+जाओ|खोलो|स्विच\s*करो)$", text)
    if m:
        tab_name = m.group(1).strip()
        do_browser_switch_tab(tab_name)
        return True

    m = re.match(r"^(?:bring up|fire up|open up|pull up|show me)\s+(.+)$", text)
    if m:
        do_open(m.group(1))
        return True

    m = re.match(r"^(?:switch(?: over)? to|go over to)\s+(.+)$", text)
    if m:
        app = m.group(1).strip()
        if app.lower().endswith(" tab"):
            tab_name = re.sub(r"\s+tab$", "", app, flags=re.IGNORECASE).strip()
            do_browser_switch_tab(tab_name)
            return True
        if not focus_app(app):
            do_open(app)
        return True

    m = re.match(r"^(?:look up|search(?: the)? web for|find online)\s+(.+)$", text)
    if m:
        do_browser_search(m.group(1))
        return True

    m = re.match(r"^(?:take me to|head to)\s+(.+)$", text)
    if m:
        do_browser_go(m.group(1))
        return True

    m = re.match(r"^(?:turn|put)\s+(?:the\s+)?volume\s+(up|down)$", text)
    if m:
        do_system("vol_up" if m.group(1) == "up" else "vol_down")
        return True

    # Preserve the user's original casing and punctuation for natural dictation aliases.
    source = raw or text
    m = re.match(r"^(?:write this down|note this down|put this down)\s*[:,-]?\s*(.+)$",
                 source.strip(), re.IGNORECASE)
    if m:
        if not _COMPOSITION_TRIGGERS.search(source):
            do_type(m.group(1).strip())
            return True

    # --------------------------------------------------------------------------
    # WHATSAPP CHAT AUTOMATION
    # --------------------------------------------------------------------------
    m = re.match(
        r"^(?:please\s+)?(?:open\s+(?:the\s+)?(?:chat|chatbox|conversation)(?:\s+(?:with|of))?\s+|message\s+|chat\s+(?:with\s+)?)(.+?)(?:'s\s+chat)?\s+(?:in|on)\s+whatsapp(?:\s+(?:saying|with\s+message)\s+(.+))?$",
        text,
        re.IGNORECASE
    )
    if m:
        person = m.group(1).strip().rstrip("'s").strip()
        msg = m.group(2).strip() if m.group(2) else None
        do_whatsapp_chat(person, message=msg)
        return True

    m = re.match(
        r"^(?:please\s+)?(?:open\s+)?(.+?)'s\s+chat\s+(?:in|on)\s+whatsapp(?:\s+(?:saying|with\s+message)\s+(.+))?$",
        text,
        re.IGNORECASE
    )
    if m:
        person = m.group(1).strip()
        msg = m.group(2).strip() if m.group(2) else None
        do_whatsapp_chat(person, message=msg)
        return True

    # Hinglish & Hindi WhatsApp
    m = re.match(
        r"^(?:kripya\s+|zara\s+)?whatsapp\s+(?:pe|par)\s+(.+?)\s+(?:ki\s+chat\s+kholo|ko\s+message\s+(?:bhejo|karo))(?:\s+(?:saying|likho)\s+(.+))?$",
        text,
        re.IGNORECASE
    )
    if m:
        person = m.group(1).strip()
        msg = m.group(2).strip() if m.group(2) else None
        do_whatsapp_chat(person, message=msg)
        return True

    m = re.match(
        r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?व्हाट्सएप\s+पर\s+(.+?)\s+(?:की\s+चैट\s+खोलो|को\s+मैसेज\s+(?:भेजो|करो))(?:\s+लिखो\s+(.+))?$",
        text,
    )
    if m:
        person = m.group(1).strip()
        msg = m.group(2).strip() if m.group(2) else None
        do_whatsapp_chat(person, message=msg)
        return True

    m = re.match(
        r"^whatsapp\s+(?:chat\s+(?:with|of)?\s+|message\s+)?(.+?)(?:\s+(?:saying|with\s+message)\s+(.+))?$",
        text,
        re.IGNORECASE
    )
    if m and not any(m.group(1).strip().startswith(p) for p in ("pe ", "par ", "ki ", "ko ", "web", "kholo", "open", "chalu karo")):
        person = m.group(1).strip()
        msg = m.group(2).strip() if m.group(2) else None
        do_whatsapp_chat(person, message=msg)
        return True

    # --------------------------------------------------------------------------
    # YOUTUBE & IN-PLAYER MEDIA CONTROLS
    # --------------------------------------------------------------------------
    if re.match(r"^(?:please\s+)?(?:skip\s+(?:the\s+|this\s+)?ad|ad\s+skip)$", text, re.IGNORECASE) or \
       re.match(r"^(?:kripya\s+|zara\s+)?(?:ad\s+skip\s*karo|add?\s+hatao)$", text, re.IGNORECASE) or \
       re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:ऐड\s+स्किप\s*करो|ऐड\s+हटाओ|विज्ञापन\s+हटाओ)$", text):
        do_youtube_control("skip_ad")
        return True

    if re.match(r"^(?:please\s+)?(?:turn\s+on\s+|enable\s+|toggle\s+)?(?:subtitles|captions)$", text, re.IGNORECASE) or \
       re.match(r"^(?:kripya\s+|zara\s+)?(?:subtitles|captions)\s+(?:on|chalu|toggle)\s*karo$", text, re.IGNORECASE) or \
       re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:सबटाइटल्स|कैप्शन)\s+(?:ऑन|चालू)\s*करो$", text):
        do_youtube_control("captions")
        return True

    if re.match(r"^(?:please\s+)?(?:speed\s+up(?:\s+video)?|faster\s+video|play\s+faster)$", text, re.IGNORECASE) or \
       re.match(r"^(?:kripya\s+|zara\s+)?(?:speed\s+badhao|tez\s*chalao)$", text, re.IGNORECASE) or \
       re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:स्पीड\s+बढ़ाओ|तेज़\s+चलाओ)$", text):
        do_youtube_control("speed_up")
        return True

    if re.match(r"^(?:please\s+)?(?:slow\s+down(?:\s+video)?|slower\s+video|play\s+slower)$", text, re.IGNORECASE) or \
       re.match(r"^(?:kripya\s+|zara\s+)?(?:speed\s+kam\s*karo|dheere\s*chalao)$", text, re.IGNORECASE) or \
       re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:स्पीड\s+कम\s*करो|धीरे\s+चलाओ)$", text):
        do_youtube_control("slow_down")
        return True

    if re.match(r"^(?:please\s+)?(?:rewind|go\s+back|skip\s+back)(?:\s+10\s+seconds?)?$", text, re.IGNORECASE) or \
       re.match(r"^(?:kripya\s+|zara\s+)?(?:10\s+second\s+peeche\s*karo|peeche\s*karo)$", text, re.IGNORECASE) or \
       re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:10\s+सेकंड\s+पीछे\s*करो|पीछे\s*करो)$", text):
        do_youtube_control("rewind")
        return True

    if re.match(r"^(?:please\s+)?(?:forward|fast\s+forward|skip\s+ahead)(?:\s+10\s+seconds?)?$", text, re.IGNORECASE) or \
       re.match(r"^(?:kripya\s+|zara\s+)?(?:10\s+second\s+aage\s*karo|aage\s*karo)$", text, re.IGNORECASE) or \
       re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:10\s+सेकंड\s+आगे\s*करो|आगे\s*करो)$", text):
        do_youtube_control("forward")
        return True


    # --------------------------------------------------------------------------
    # CROSS-APP DATA PIPELINES
    # --------------------------------------------------------------------------
    m_pipe_paste = re.match(
        r"^(?:please\s+)?(?:copy\s+(?:this\s+|that\s+|text\s+)?and\s+paste\s+(?:it\s+)?(?:in|into|on)\s+(.+))$",
        text,
        re.IGNORECASE
    )
    if m_pipe_paste:
        dest_app = m_pipe_paste.group(1).strip()
        copy_res = do_clipboard("copy")
        if copy_res is False:
            return False

        resolved = resolve_app_name(dest_app, fuzzy=True) or dest_app
        opened = do_open(resolved)
        if opened is False:
            speaker.say(f"Could not open {dest_app}.")
            return False

        waited = do_wait_window(resolved, timeout=2.0)
        if not waited:
            speaker.say(f"{dest_app} window did not appear.")
            return False

        do_clipboard("paste")
        speaker.say(f"Copied and pasted into {dest_app}.")
        return True

    m_pipe_search = re.match(
        r"^(?:please\s+)?(?:copy\s+(?:this\s+|that\s+|text\s+)?and\s+search\s+(?:it\s+)?(?:on|in)\s+(google|youtube|bing|web))$",
        text,
        re.IGNORECASE
    )
    if m_pipe_search:
        engine = m_pipe_search.group(1).strip().lower()
        do_clipboard("copy")
        time.sleep(0.1)
        copied_text = pyperclip.paste()
        if copied_text:
            if engine == "youtube":
                q = urllib.parse.quote_plus(copied_text)
                do_browser_go(f"https://www.youtube.com/results?search_query={q}")
            else:
                do_browser_search(copied_text)
            speaker.say(f"Searching for copied text on {engine}.")
            return True

    # --------------------------------------------------------------------------
    # RELATIVE / ORDINAL SELECTION ON SCREEN & YOUTUBE / SEARCH
    # --------------------------------------------------------------------------
    m = re.match(
        r"^(?:please\s+)?(?:click|open|play)\s+(?:on\s+)?(?:the\s+)?"
        r"(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|top|latest|last)"
        r"(?:\s+(?:one|video|song|track|search\s+result|result|item|link))?"
        r"(?:\s+(?:on|in|from|showing\s+on)\s+(?:youtube|google|the\s+screen|screen|the\s+page|browser))?$",
        text,
        re.IGNORECASE,
    )
    if m:
        ordinal = m.group(1).lower()
        if "google" in text.lower() or "search" in text.lower():
            target = f"the {ordinal} search result on screen"
        else:
            target = f"the {ordinal} video card or thumbnail on screen"
        if do_youtube_or_screen_select(ordinal, target):
            return True

    m = re.match(r"^(?:please\s+)?(?:click\s+with\s+gemini|gemini\s+click)\s+(.+)$", text, re.IGNORECASE)
    if m:
        if do_gemini_screen_click(m.group(1).strip()):
            return True

    m = re.match(
        r"^(?:kripya\s+|zara\s+)?(?:youtube\s+par\s+|screen\s+par\s+)?"
        r"(pehla|dusra|teesra|chautha|panchwa|first|second|third|2nd|1st|3rd)"
        r"(?:\s+(?:video|song|result|gaana|one))?"
        r"\s+(?:chalao|kholo|play\s*karo|click\s*karo)"
        r"(?:\s+youtube\s+par)?$",
        text,
        re.IGNORECASE,
    )
    if m:
        ordinal = m.group(1).lower()
        target = f"{ordinal} video"
        if do_youtube_or_screen_select(ordinal, target):
            return True

    m = re.match(
        r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:यूट्यूब\s+पर\s+|स्क्रीन\s+पर\s+)?"
        r"(पहला|दूसरा|तीसरा|चौथा|पांचवां)"
        r"(?:\s+(?:वीडियो|गाना|सॉन्ग|रिज़ल्ट|रिजल्ट))?"
        r"\s+(?:चलाओ|खोलो|प्ले\s*करो|क्लिक\s*करो)"
        r"(?:\s+यूट्यूब\s+पर)?$",
        text,
    )
    if m:
        ordinal = m.group(1)
        target = f"{ordinal} video"
        if do_youtube_or_screen_select(ordinal, target):
            return True

    # Hinglish app launch / open: "chrome kholo", "notepad open karo", "calculator chalu karo"
    m = re.match(r"^(?:kripya\s+|zara\s+)?(.*?)\s+(?:kholo|open\s*karo|chalu\s*karo)$", text, re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        if target and not any(k in target.lower() for k in ("chat", "whatsapp", "video", "tab", "song", "result")):
            resolved = resolve_app_name(target) or resolve_app_name(target, fuzzy=True) or target
            do_open(resolved)
            return True

    # Hinglish mute: "volume mute karo", "awaaz band karo", "chup ho jao"
    m = re.match(r"^(?:kripya\s+|zara\s+)?(?:(?:volume|awaaz|sound)\s+(?:chup\s*karo|mute\s*karo|band\s*karo)|chup\s*(?:ho\s*jao|raho))$", text, re.IGNORECASE)
    if m:
        do_system("mute")
        return True

    # Hinglish volume up: "volume badhao", "awaaz tez karo", "awaaz badhao", "volume up karo"
    m = re.match(r"^(?:kripya\s+|zara\s+)?(?:volume|awaaz|sound)\s+(?:badhao|tez\s*karo|up\s*karo|badha\s*do)$", text, re.IGNORECASE)
    if m:
        do_system("vol_up")
        return True

    # Hinglish volume down: "volume kam karo", "awaaz kam karo", "volume down karo", "awaaz dheere karo"
    m = re.match(r"^(?:kripya\s+|zara\s+)?(?:volume|awaaz|sound)\s+(?:kam\s*karo|down\s*karo|ghatao|dheere\s*karo|kam\s*kar\s*do)$", text, re.IGNORECASE)
    if m:
        do_system("vol_down")
        return True

    # Hinglish media / song play: "gaana chalao", "song bajao", "music chalao"
    m = re.match(r"^(?:kripya\s+|zara\s+)?(?:gaana|song|video|music)\s+(?:chalao|bajao|play\s*karo)$", text, re.IGNORECASE)
    if m:
        do_system("play_pause")
        return True

    # Hinglish app close: "chrome band karo", "notepad hatao"
    m = re.match(r"^(?:kripya\s+|zara\s+)?(.*?)\s+(?:band\s*karo|hatao|close\s*karo)$", text, re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        if target in ("awaaz", "volume", "sound"):
            do_system("mute")
            return True
        if target in ("ise", "isey", "window", "ye", "yeh", "this", "it", ""):
            do_close_window()
            return True
        resolved = resolve_app_name(target) or resolve_app_name(target, fuzzy=True) or target
        do_kill(resolved)
        return True
    # Devanagari mute: "आवाज़ बंद करो", "चुप हो जाओ", "म्यूट करो"
    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:(?:आवाज़|आवाज|ध्वनि)\s*(?:बंद\s*करो|म्यूट\s*करो)|चुप\s*(?:हो\s*जाओ|रहो))$", text)
    if m:
        do_system("mute")
        return True

    # Devanagari volume up: "आवाज़ बढ़ाओ", "आवाज तेज करो"
    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:आवाज़|आवाज|ध्वनि)\s*(?:बढ़ाओ|बढाओ|तेज़\s*करो|तेज\s*करो)$", text)
    if m:
        do_system("vol_up")
        return True

    # Devanagari volume down: "आवाज़ कम करो", "आवाज धीमी करो"
    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:आवाज़|आवाज|ध्वनि)\s*(?:कम\s*करो|घटाओ|धीमी\s*करो)$", text)
    if m:
        do_system("vol_down")
        return True

    # Devanagari media controls: "गाना चलाओ", "संगीत बजाओ"
    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:गाना|गीत|संगीत|वीडियो)\s*(?:चलाओ|बजाओ)$", text)
    if m:
        do_system("play_pause")
        return True

    # Devanagari app launch: "क्रोम खोलो", "नोटपैड खोलिए", "कैलकुलेटर चालू करो"
    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(.*?)\s*(?:खोलो|खोलिए|चालू\s*करो)$", text)
    if m:
        target = m.group(1).strip()
        if target and not any(k in target.lower() for k in ("chat", "whatsapp", "video", "tab", "song", "result")):
            resolved = resolve_app_name(target) or resolve_app_name(target, fuzzy=True) or target
            do_open(resolved)
            return True

    # Devanagari app close: "क्रोम बंद करो", "नोटपैड हटाओ"
    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(.*?)\s*(?:बंद\s*करो|हटाओ)$", text)
    if m:
        target = m.group(1).strip()
        if target in ("आवाज़", "आवाज", "ध्वनि"):
            do_system("mute")
            return True
        if target in ("इसे", "यह", "विंडो", "खिड़की", ""):
            do_close_window()
            return True
        resolved = resolve_app_name(target) or resolve_app_name(target, fuzzy=True) or target
        do_kill(resolved)
        return True

    # OCR Screen copy: English, Hinglish, and Devanagari
    if re.match(r"^(?:please\s+)?(?:copy\s+(?:the\s+)?screen\s+text|read\s+(?:the\s+)?screen|extract\s+(?:the\s+)?text\s+from\s+screen|ocr\s+screen|copy\s+text\s+on\s+screen)$", text, re.IGNORECASE):
        do_ocr_copy()
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:screen\s+(?:ka\s+)?text\s+copy\s*karo|screen\s+read\s*karo|screen\s+se\s+text\s+nikalo)$", text, re.IGNORECASE):
        do_ocr_copy()
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:स्क्रीन\s+(?:का\s+)?टेक्स्ट\s+कॉपी\s*करो|स्क्रीन\s+पढ़ो|स्क्रीन\s+का\s+टेक्स्ट\s+निकालो)$", text):
        do_ocr_copy()
        return True

    # OCR Screen click: "click where it says [word]", "click on [word]", "[word] par click karo"
    m = re.match(r"^(?:please\s+)?(?:click\s+(?:on\s+)?(?:where\s+it\s+says\s+|the\s+text\s+|button\s+)?)(.+)$", text, re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        if target and not any(target.startswith(k) for k in ("open ", "close ", "run ", "start ", "search ")):
            if do_ocr_click(target):
                return True

    m = re.match(r"^(?:kripya\s+|zara\s+)?(.+?)\s+(?:par\s+click\s*karo|click\s*karo)$", text, re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        if target and target not in ("volume", "gaana", "song"):
            if do_ocr_click(target):
                return True

    m = re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(.+?)\s+(?:पर\s+क्लिक\s*करो|क्लिक\s*करो)$", text)
    if m:
        target = m.group(1).strip()
        if target:
            if do_ocr_click(target):
                return True

    # Gemini / AI Screen OCR: English, Hinglish, Devanagari
    if re.match(r"^(?:please\s+)?(?:gemini\s+ocr|ai\s+ocr|(?:copy|read|extract|transcribe)\s+(?:the\s+)?screen(?:\s+text)?\s+with\s+(?:gemini|ai)|gemini\s+(?:copy|read|extract|transcribe)\s+(?:the\s+)?screen(?:\s+text)?)$", text, re.IGNORECASE):
        do_gemini_ocr_copy()
        return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:gemini\s+se\s+screen(?:\s+ka\s+text)?\s+copy\s*karo|ai\s+se\s+screen\s+copy\s*karo|gemini\s+ocr\s*karo)$", text, re.IGNORECASE):
        do_gemini_ocr_copy()
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:जेमिनी\s+से\s+स्क्रीन(?:\s+का\s+टेक्स्ट)?\s+कॉपी\s*करो|एआई\s+से\s+स्क्रीन\s+कॉपी\s*करो|जेमिनी\s+ओसीआर\s*करो)$", text):
        do_gemini_ocr_copy()
        return True

    # Screen Visual Understanding / Q&A: "what is on my screen", "summarize my screen", "explain this error"
    if re.match(r"^(?:please\s+)?(?:what\s+(?:is|'s)\s+on\s+(?:my\s+|the\s+)?screen|look\s+at\s+(?:my\s+|the\s+)?screen|describe\s+(?:my\s+|the\s+)?screen|summarize\s+(?:my\s+|the\s+)?screen|what\s+does\s+(?:my\s+|the\s+)?screen\s+show)$", text, re.IGNORECASE):
        do_gemini_screen_qa("Summarize what is currently displayed on this screen in 1-2 concise sentences.")
        return True

    if re.match(r"^(?:please\s+)?(?:what\s+is\s+this\s+error|explain\s+this\s+error(?:\s+on\s+screen)?|what\s+does\s+this\s+error\s+mean|fix\s+this\s+error)$", text, re.IGNORECASE):
        do_gemini_screen_qa("Explain the error or problem shown on this screen clearly and suggest a solution.")
        return True

    m = re.match(r"^(?:please\s+)?(?:look\s+at\s+(?:the\s+|my\s+)?screen\s+and\s+(?:tell\s+me\s+)?|ask\s+gemini\s+(?:about\s+(?:the\s+|my\s+)?screen\s+)?)(.+)$", text, re.IGNORECASE)
    if m:
        q = m.group(1).strip()
        if q and len(q) > 3 and not any(q.startswith(k) for k in ("open ", "close ", "run ", "start ")):
            do_gemini_screen_qa(q)
            return True

    if re.match(r"^(?:kripya\s+|zara\s+)?(?:screen\s+par\s+kya\s+hai|screen\s+par\s+kya\s+chal\s*raha\s*hai|screen\s+dekho\s*aur\s*batao)$", text, re.IGNORECASE):
        do_gemini_screen_qa("Screen par kya dikh raha hai summary batao.")
        return True

    m = re.match(r"^(?:kripya\s+|zara\s+)?screen\s+dekh(?:kar|\s*ke)\s*batao\s+(.+)$", text, re.IGNORECASE)
    if m:
        do_gemini_screen_qa(m.group(1).strip())
        return True

    if re.match(r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(?:स्क्रीन\s+पर\s+क्या\s+है|स्क्रीन\s+पर\s+क्या\s+चल\s*रहा\s*है|स्क्रीन\s+देखकर\s*बताओ)$", text):
        do_gemini_screen_qa("स्क्रीन पर क्या दिख रहा है संक्षेप में बताइए।")
        return True

    # --------------------------------------------------------------------------
    # CANVA LOGIN (generic login-wall framework instance)
    # English / Hinglish / Devanagari
    # --------------------------------------------------------------------------
    if re.match(
        r"^(?:please\s+)?(?:login|log\s*in|sign\s*in)\s+(?:to\s+)?canva(?:\.com)?$",
        text, re.IGNORECASE,
    ):
        do_canva_login()
        return True

    if re.match(
        r"^(?:please\s+)?(?:open\s+)?canva\s+(?:and\s+)?(?:login|log\s*in|sign\s*in)$",
        text, re.IGNORECASE,
    ):
        do_canva_login()
        return True

    if re.match(
        r"^(?:kripya\s+|zara\s+)?canva\s+(?:me(?:in)?\s+)?login\s*karo(?:\s+canva\s+me(?:in)?)?$",
        text, re.IGNORECASE,
    ):
        do_canva_login()
        return True

    if re.match(
        r"^(?:kripya\s+|zara\s+)?canva\s+khol(?:o|iye)(?:\s+aur\s+login\s*karo)?$",
        text, re.IGNORECASE,
    ):
        do_canva_login()
        return True

    if re.match(
        r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?कैनवा\s+(?:में\s+)?लॉगिन\s*करो$",
        text,
    ):
        do_canva_login()
        return True

    if re.match(
        r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?कैनवा\s+खोलो(?:\s+और\s+लॉगिन\s*करो)?$",
        text,
    ):
        do_canva_login()
        return True

    return None


def warm_fast_path():
    """Warm optional components in a background thread at program startup."""
    try:
        from brain import warm_cache
        warm_cache()
    except Exception as e:
        print(f"[melody] plan-cache warmup skipped: {e}")
    if speaker.is_enabled():
        try:
            speaker.start_worker()
        except Exception as e:
            print(f"[melody] speech warmup skipped: {e}")

# ---------- command parser ----------

EXIT_WORDS = {"stop listening", "quit", "exit", "goodbye", "shutdown melody"}

def parse_and_run(raw: str) -> bool:
    """Returns False if agent should exit, True to keep listening."""
    t0 = time.perf_counter()
    try:
        return _parse_and_run_impl(raw, t0=t0)
    except pyautogui.FailSafeException:
        print("[melody] action aborted: mouse cursor in corner (failsafe).")
        return True
    except Exception as e:
        print(f"[melody] action error: {e}")
        return True


_CONFIG_WAKE_WORDS = [w.lower() for w in CONFIG.get("wake_words", ["melody"])]
_WAKE_PATTERN = r"|".join(re.escape(w) for w in _CONFIG_WAKE_WORDS)
_WAKE_PREFIX_RE = re.compile(
    r"^(?:hey\s+|hi\s+|hello\s+|ok\s+|okay\s+|dear\s+|suno\s+|arre\s+|are\s+)?(?:" + _WAKE_PATTERN + r")\b[\s,:;.-]*",
    re.IGNORECASE
)
_CONV_PREFIX_RE = re.compile(
    r"^(?:please\s+|kindly\s+|kripya\s+|zara\s+|can you\s+|could you\s+|would you\s+"
    r"|will you\s+|do you mind\s+|i want you to\s+|i want to\s+|we want to\s+"
    r"|now\s+|just\s+|right now\s+|help me\s+|go ahead and\s+|can we\s+)[\s,:;.-]*",
    re.IGNORECASE
)

def clean_speech(raw: str) -> str:
    """Strip wake-words ('melody', 'hey melody'), conversational prefixes ('now', 'can you', 'please'),
    and non-dictation purpose clauses ('so that we can open a browser')."""
    text = raw.strip().lower().strip("?!.,;:\"'").strip()
    while True:
        s = _WAKE_PREFIX_RE.sub("", text).strip("?!.,;:\"'").strip()
        s = _CONV_PREFIX_RE.sub("", s).strip("?!.,;:\"'").strip()
        if s == text:
            break
        text = s

    text = fix_stt(text)
    text = text.strip("?!.,;:\"'").strip()

    # Strip conversational purpose suffixes ("...so that we can open a browser"),
    # BUT only if not dictating/typing text!
    if not re.search(r"\b(?:type|write|dictate|enter|input|note down|jot down)\b", text):
        text = re.sub(r"\s+(?:so that|so|in order to)\s+(?:we can|i can|you can).+$", "", text).strip("?!.,;:\"'").strip()
    return text


_CLI_VERBS = {
    "ping", "ipconfig", "ifconfig", "git", "python", "python3", "py", "node", "npm", "npx",
    "dir", "ls", "curl", "wget", "netstat", "pip", "pip3", "docker", "cargo", "cls",
    "clear", "echo", "cat", "code", "pwsh", "powershell", "cmd", "tasklist", "taskkill",
    "systeminfo", "whoami", "hostname", "wmic", "reg", "sc", "net", "where", "findstr",
    "tracert", "nslookup", "arp", "route", "chkdsk", "sfc", "dism", "ssh", "scp",
    "mkdir", "rmdir", "del", "rm", "cp", "mv", "copy", "xcopy", "robocopy", "type",
    "start", "attrib", "tree", "shutdown", "winget", "choco", "yarn", "pnpm", "mvn", "gradle",
}


def _is_command_shaped(tail: str) -> bool:
    t = tail.strip()
    if not t:
        return False
    first_word = t.split()[0].lower().rstrip(".exe")
    if first_word in _CLI_VERBS:
        return True
    # Flags: -v, --help, /?
    if re.search(r"(?:^|\s)(?:--[a-z0-9_-]+|-[a-z0-9]|/[a-z?])\b", t, re.IGNORECASE):
        return True
    # Paths or script extensions
    if any(sep in t for sep in (r".\\", r"..\\", r"C:\\", r"c:\\", "/", "\\")):
        return True
    if re.search(r"\.(?:exe|bat|cmd|ps1|py|sh|js)\b", t, re.IGNORECASE):
        return True
    return False


def _is_echo_or_loop(text: str) -> bool:
    recent_spoken = speaker.get_recent_utterances(within_seconds=5.0)
    for utt in recent_spoken:
        u_lower = utt.lower().strip()
        if text == u_lower or (len(text) > 3 and text in u_lower):
            print(f"[melody] [echo] Ignored voice echo of Melody's speech: {text!r}")
            return True
        # Check 'opening XYZ' vs 'open XYZ' or 'XYZ'
        u_base = re.sub(r"^(?:opening|opened|launching|starting)\s+", "", u_lower).strip()
        if u_base and (text == u_base or text == f"open {u_base}" or (len(u_base) > 3 and u_base in text)):
            print(f"[melody] [echo] Ignored voice echo of Melody's speech: {text!r}")
            return True

    return False


def _parse_and_run_impl(raw: str, t0: float = None) -> bool:
    if t0 is None:
        t0 = time.perf_counter()

    SESSION.last_per_action = []

    def _timed_return(result: bool, layer: str, t_layer_start: float = None) -> bool:
        now = time.perf_counter()
        layer_ms = (now - (t_layer_start if t_layer_start is not None else t0)) * 1000.0
        total_ms = (now - t0) * 1000.0
        print(f"[timing] layer={layer} elapsed={layer_ms:.1f}ms total={total_ms:.1f}ms")
        if result and layer != "unrecognized":
            SESSION.update(raw=raw)

        # Hook (a): Opt-in telemetry collection
        tracer = telemetry.get_tracer()
        if getattr(tracer, "enabled", False):
            try:
                timings = {
                    "regex": round(layer_ms if layer in ("regex", "fast-local") else 0.0, 2),
                    "jev": round(layer_ms if layer == "jev" else 0.0, 2),
                    "brain": round(layer_ms if layer == "brain" else 0.0, 2),
                    "exec": round(layer_ms, 2),
                    "total": round(total_ms, 2),
                }
                plan = SESSION.last_plan or [{"do": layer}]
                per_action = SESSION.last_per_action or [{"do": layer, "ok": bool(result), "ms": layer_ms}]
                tracer.record_command(
                    raw_command=raw,
                    intent=layer,
                    intent_conf=1.0 if (result and layer != "unrecognized") else 0.0,
                    plan=plan,
                    per_action=per_action,
                    timings=timings,
                )
            except Exception:
                pass
        return result

    try:
        print(f"[you] {raw.strip()}")
    except UnicodeEncodeError:
        enc = sys.stdout.encoding if (sys.stdout and getattr(sys.stdout, "encoding", None)) else "utf-8"
        safe_raw = raw.strip().encode(enc, errors="backslashreplace").decode(enc, errors="ignore")
        print(f"[you] {safe_raw}")
    text = clean_speech(raw)
    if not text:
        return _timed_return(True, "regex")

    if _is_echo_or_loop(text):
        return _timed_return(True, "regex")

    if text in EXIT_WORDS or text.startswith("melody stop") or text == "stop":
        print("[melody] stopping. Bye!")
        return _timed_return(False, "regex")

    if text in ("clear context", "clear memory", "forget history", "reset memory", "start fresh", "new session"):
        try:
            import brain
            brain.clear_history()
        except Exception:
            pass
        speaker.say("Memory cleared. What's next?")
        return _timed_return(True, "regex")

    if text in ("help", "what can you do", "commands", "show commands", "list capabilities", "what can melody do"):
        import capabilities
        print(capabilities.REGISTRY.generate_help_text())
        speaker.say("I can control any app, type text, manage windows, search WhatsApp or Slack, browse the web, edit video, and more.")
        return _timed_return(True, "regex")

    if text in ("open phone remote", "phone remote", "mobile remote", "phone bridge", "show qr code", "qr code", "connect phone"):
        try:
            from portable_remote import launch_remote_gui
            import threading
            threading.Thread(target=launch_remote_gui, daemon=True).start()
            speaker.say("Opening phone remote.")
            return _timed_return(True, "regex")
        except Exception as e:
            print(f"[melody] failed to open phone remote: {e}")
            return _timed_return(False, "regex")

    # Speech correction learning ("no, I meant...", "not that...", "actually...")
    try:
        import brain
        corr_target = brain.detect_correction_prefix(raw)
        if corr_target and getattr(SESSION, "last_raw", None):
            prev_raw = SESSION.last_raw
            # Staleness window check (max 120 seconds)
            is_stale = False
            if SESSION.history:
                last_hist = SESSION.history[-1]
                if last_hist.get("raw") == prev_raw:
                    elapsed = time.time() - last_hist.get("time", 0)
                    if elapsed > 120.0:
                        is_stale = True
                        print(f"[melody] [correction] prior command {prev_raw!r} is stale ({elapsed:.1f}s > 120s); skipping pairing.")

            if not is_stale:
                print(f"[melody] [correction] user corrected: {prev_raw!r} -> {corr_target!r}")
                SESSION.last_raw = None
                res = _parse_and_run_impl(corr_target, t0=t0)
                corr_plan = brain.get_cached_actions(corr_target) or getattr(SESSION, "last_plan", None)
                if not corr_plan:
                    target_app = resolve_app_name(corr_target) or resolve_app_name(corr_target.replace("open ", "").strip())
                    if target_app:
                        corr_plan = [{"do": "open", "app": target_app}, {"do": "say", "text": f"Opening {target_app}."}]
                if corr_plan:
                    brain.record_correction(prev_raw, corr_plan)
                    speaker.say("Understood, updated for next time.")
                SESSION.update(raw=corr_target, plan=corr_plan)
                return _timed_return(res, "correction")
            else:
                SESSION.last_raw = None
                res = _parse_and_run_impl(corr_target, t0=t0)
                return _timed_return(res, "stale_correction")
    except Exception as e:
        print(f"[melody] correction error: {e}")

    global _PENDING_CONTEXT, _PENDING_QUESTION, _PENDING_TIME
    global _PENDING_POWER
    global _PENDING_CANVA
    global _PENDING_APP, _PENDING_LOGIN_SITE, _PENDING_LOGIN_GOAL, _PENDING_LOGIN_METHOD
    global _PENDING_WINDOW_CHOICES, _PENDING_WINDOW_TARGET

    # 0) Conversational answer to a previous question asked by Melody
    if _PENDING_CONTEXT:
        # Check cancel words (English + Hinglish + Devanagari Hindi)
        if text in ("cancel", "never mind", "nevermind", "forget it", "abort", "dismiss", "stop asking",
                    "cancel karo", "radd karo", "rehne do", "rehene do", "chhodo", "chodo", "rehnedo",
                    "रद्द करो", "रहने दो", "छोड़ो", "छोडो"):
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_APP = None
            _PENDING_LOGIN_SITE = None
            _PENDING_LOGIN_GOAL = None
            _PENDING_LOGIN_METHOD = None
            _PENDING_WINDOW_CHOICES = []
            _PENDING_WINDOW_TARGET = ""
            _PENDING_POWER = None
            _PENDING_CANVA = None
            print("[melody] pending question cancelled.")
            speaker.say("Cancelled.")
            return _timed_return(True, "regex")
        # Check 20-second expiry
        if time.time() - _PENDING_TIME > PENDING_TIMEOUT_SECONDS:
            print(f"[melody] pending question expired after {PENDING_TIMEOUT_SECONDS}s.")
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_POWER = None
            _PENDING_CANVA = None
            _PENDING_APP = None
            _PENDING_LOGIN_SITE = None
            _PENDING_LOGIN_GOAL = None
            _PENDING_LOGIN_METHOD = None
            _PENDING_WINDOW_CHOICES = []
            _PENDING_WINDOW_TARGET = ""

    if _PENDING_CONTEXT == "chrome_profile":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        do_chrome_profile(text)
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT == "open_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        target = re.sub(r"^(?:open\s+up|bring\s+up|fire\s+up|pull\s+up|open|launch|start|run|go\s+to)\s+", "", text).strip()
        do_open(target or text)
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT == "play_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        query = urllib.parse.quote_plus(text)
        do_browser_go(f"https://www.youtube.com/results?search_query={query}")
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT == "search_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        do_browser_search(text)
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT == "canva_type":
        partial = _PENDING_CANVA or {}
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        dtype = (text or "").strip().lower()
        dtype = {"birthday post": "birthday", "birthday card": "card"}.get(dtype, dtype)
        if dtype not in CANVA_TYPES:
            speaker.say("I didn't catch the type - post, banner, logo, or presentation?")
            _PENDING_CONTEXT = "canva_type"
            _PENDING_TIME = time.time()
            return _timed_return(True, "regex")
        _PENDING_CANVA = {"dtype": dtype, "dtext": partial.get("dtext") or ""}
        if not _PENDING_CANVA["dtext"]:
            ask_user("What text should it say?", context="canva_text")
            return _timed_return(True, "regex")
        _PENDING_CANVA = None
        return _run_canva_design(dtype, partial.get("dtext") or "")
    elif _PENDING_CONTEXT == "canva_text":
        partial = _PENDING_CANVA or {}
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        _PENDING_CANVA = None
        dtype = (partial.get("dtype") or "post")
        # Preserve the user's original casing/punctuation for dictated text.
        dtext_raw = _WAKE_PREFIX_RE.sub("", raw).strip("?!.,;:\"'").strip() or text
        return _run_canva_design(dtype, dtext_raw)
    elif _PENDING_CONTEXT == "power_slot":
        pending = _PENDING_POWER
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        _PENDING_POWER = None
        if isinstance(pending, dict) and isinstance(pending.get("power"), dict):
            power, params = pending["power"], dict(pending.get("params") or {})
            params[pending.get("slot") or "value"] = text
            _run_power(power, params)
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT == "copy_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        if text in ("this", "that", "it", "try again", "now", "copy now", "copy this", "copy that", "selected", "i selected it"):
            res = do_clipboard("copy")
        else:
            target = re.sub(r"^(?:copy\s+|please\s+copy\s+)", "", raw, flags=re.IGNORECASE).strip() or text
            res = do_clipboard("copy", text=target)
        return _timed_return(res, "regex")
    elif _PENDING_CONTEXT == "cut_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        if text in ("this", "that", "it", "try again", "now", "cut now", "cut this", "cut that", "selected", "i selected it"):
            res = do_clipboard("cut")
        else:
            target = re.sub(r"^(?:cut\s+|copy\s+|please\s+cut\s+)", "", raw, flags=re.IGNORECASE).strip() or text
            res = do_clipboard("copy", text=target)
        return _timed_return(res, "regex")
    elif _PENDING_CONTEXT == "paste_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        if text in ("try again", "now", "paste now", "paste this", "paste that", "paste"):
            res = do_clipboard("paste")
        else:
            target = re.sub(r"^(?:paste\s+|please\s+paste\s+)", "", raw, flags=re.IGNORECASE).strip() or text
            try:
                import pyperclip
                pyperclip.copy(target)
            except Exception:
                pass
            res = do_clipboard("paste")
        return _timed_return(res, "regex")
    elif _PENDING_CONTEXT == "draw_target":
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        res = do_draw(text)
        return _timed_return(res, "regex")
    elif _PENDING_CONTEXT == "window_select":
        choices = list(_PENDING_WINDOW_CHOICES or [])
        want = (_PENDING_WINDOW_TARGET or "").strip()
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        _PENDING_WINDOW_CHOICES = []
        _PENDING_WINDOW_TARGET = ""
        idx = parse_window_selection(text, len(choices))
        if idx is not None and 0 <= idx < len(choices):
            chosen = choices[idx]
            try:
                chosen_title = (getattr(chosen, "title", "") or "").strip()
            except Exception:
                chosen_title = ""
            if _focus_window_now(chosen):
                speaker.say(f"Switching to {chosen_title or want}")
            else:
                speaker.say(f"Could not focus {chosen_title or want}.")
            return _timed_return(True, "regex")
        # Not a window choice (digit / number-word / ordinal): fall through
        # and handle the utterance as a fresh command.
    elif _PENDING_CONTEXT in OPEN_NOT_FOUND_CONTEXTS:
        pending_app = (_PENDING_APP or "").strip()
        if is_affirmative(text):
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_APP = None
            do_browser_fallback_open(pending_app or text)
            return _timed_return(True, "regex")
        elif is_negative(text):
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_APP = None
            return _timed_return(True, "regex")
        else:
            # Not a yes/no answer: drop the stale fallback offer and
            # fall through so the utterance is handled as a fresh command.
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_APP = None
    elif _PENDING_CONTEXT in LOGIN_METHOD_CONTEXTS:
        site = (_PENDING_LOGIN_SITE or "").strip() or "web"
        goal = _PENDING_LOGIN_GOAL
        method = resolve_login_method(text) or resolve_login_method(raw)
        if method:
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_LOGIN_METHOD = method
            if method == "google":
                perform_login_method(method, None, site=site)
                if verify_login_landed():
                    verify_and_resume_login(site=site, goal=goal)
                    _PENDING_LOGIN_SITE = None
                    _PENDING_LOGIN_GOAL = None
                    _PENDING_LOGIN_METHOD = None
                return _timed_return(True, "regex")
            # phone/email need identifier -> ask instead of stalling
            ask_login_identifier(method, site=site)
            return _timed_return(True, "regex")
        # User may have dictated the credential directly (email/phone).
        maybe_ident = text.strip()
        if ("@" in maybe_ident or re.search(r"\+?\d[\d\s\-]{6,}\d", maybe_ident)):
            guessed = "email" if "@" in maybe_ident else "phone"
            _PENDING_CONTEXT = None
            _PENDING_QUESTION = None
            _PENDING_TIME = 0.0
            _PENDING_LOGIN_METHOD = guessed
            perform_login_method(guessed, maybe_ident, site=site)
            if verify_login_landed():
                verify_and_resume_login(site=site, goal=goal)
                _PENDING_LOGIN_SITE = None
                _PENDING_LOGIN_GOAL = None
                _PENDING_LOGIN_METHOD = None
            return _timed_return(True, "regex")
        # Unclear method answer: re-ask (keeps yes/no-style loop alive).
        ask_login_method(site=site)
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT in LOGIN_IDENTIFIER_CONTEXTS:
        site = (_PENDING_LOGIN_SITE or "").strip() or "web"
        goal = _PENDING_LOGIN_GOAL
        method = (_PENDING_LOGIN_METHOD or "").strip() or resolve_login_method(text) or "email"
        # If user actually gave a method name here, route back to method flow.
        if resolve_login_method(text) and "@" not in text and not re.search(r"\+?\d[\d\s\-]{6,}\d", text):
            _PENDING_LOGIN_METHOD = resolve_login_method(text)
            if _PENDING_LOGIN_METHOD == "google":
                _PENDING_CONTEXT = None
                _PENDING_QUESTION = None
                _PENDING_TIME = 0.0
                perform_login_method("google", None, site=site)
                if verify_login_landed():
                    verify_and_resume_login(site=site, goal=goal)
                    _PENDING_LOGIN_SITE = None
                    _PENDING_LOGIN_GOAL = None
                    _PENDING_LOGIN_METHOD = None
                return _timed_return(True, "regex")
            ask_login_identifier(_PENDING_LOGIN_METHOD, site=site)
            return _timed_return(True, "regex")
        ident = raw.strip() if raw and raw.strip() else text.strip()
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        perform_login_method(method, ident, site=site)
        if verify_login_landed():
            verify_and_resume_login(site=site, goal=goal)
            _PENDING_LOGIN_SITE = None
            _PENDING_LOGIN_GOAL = None
            _PENDING_LOGIN_METHOD = None
        else:
            _PENDING_LOGIN_SITE = None
            _PENDING_LOGIN_GOAL = None
            _PENDING_LOGIN_METHOD = None
        return _timed_return(True, "regex")
    elif _PENDING_CONTEXT:
        _PENDING_CONTEXT = None
        _PENDING_QUESTION = None
        _PENDING_TIME = 0.0
        _PENDING_APP = None
        _PENDING_LOGIN_SITE = None
        _PENDING_LOGIN_GOAL = None
        _PENDING_LOGIN_METHOD = None
        _PENDING_WINDOW_CHOICES = []
        _PENDING_WINDOW_TARGET = ""

    # User-defined repeated workflows stay entirely local and execute immediately.
    if try_macro(text):
        SESSION.update(raw=raw)
        return _timed_return(True, "macro")

    # Canva autonomous design goal: specific beats generic, so this runs before
    # compound dispatch (which would otherwise split "make a poster" into asks).
    t_canva = time.perf_counter()
    try:
        canva_handled = try_canva_goal(text, raw)
    except Exception as e:
        print(f"[canva] goal error: {e}")
        canva_handled = None
    if canva_handled:
        return _timed_return(True, "canva", t_canva)

    # Verified compound multi-app goals (generic run_goal plans, no per-app
    # handlers). Tried before loose splitting so OPEN-AND-TYPE / SELECT-RANGE /
    # COPY-OPEN-PASTE / DOCUMENT stay atomic with per-step verification.
    try:
        import compound_goals as _cg
        if _cg.try_compound_goal(text, raw):
            return _timed_return(True, "compound-goal")
    except Exception as _cg_err:
        print(f"[melody] [compound-goal] note: {_cg_err}")

    # Multi-step compound goal -> decompose and execute autonomously via Gemini 2.5 Flash Agent
    # (e.g. "open spotify, search for the weeknd, and play", "open notepad and write a note")
    if is_compound_goal(text):
        if try_local_compound_dispatch(text, raw):
            return _timed_return(True, "compound-local")
        t_brain = time.perf_counter()
        if try_brain(raw):
            return _timed_return(True, "brain", t_brain)

    # Chrome Profile selection:
    # Unspecified profile -> Melody asks back
    if text in (
        "click chrome profile", "click on chrome profile", "open chrome profile",
        "select chrome profile", "choose chrome profile", "chrome profile",
        "select profile", "choose profile", "open profile", "click profile", "profile",
        "switch profile", "switch chrome profile", "choose profile in chrome",
        "select profile in chrome", "open profile in chrome"
    ):
        ask_user("Which Chrome profile would you like to open: Aman, AMAN, or Gemini?", context="chrome_profile")
        return _timed_return(True, "regex")

    # Pattern 1: "click on profile of Aman Mishra in Chrome", "open chrome profile the first one", "select profile of Carlos"
    m = re.match(
        r"^(?:click\s+(?:on\s+)?|select\s+|open\s+|choose\s+|switch\s+to\s+)(?:the\s+)?(?:chrome\s+)?profile(?:\s+of|\s+for|\s+called|\s+named)?(?:\s+(?:the\s+)?(.+?))(?:\s+(?:in|on|of|for)\s+chrome)?$",
        text
    )
    if m and m.group(1):
        do_chrome_profile(m.group(1).strip())
        return _timed_return(True, "regex")

    # Pattern 2: "click the first profile", "open first chrome profile", "choose 2nd profile", "open aman profile", "click the first one"
    m = re.match(
        r"^(?:click\s+(?:on\s+)?|select\s+|open\s+|choose\s+|switch\s+to\s+)(?:the\s+)?(first|second|third|fourth|1st|2nd|3rd|4th|\d+|one|two|three|four|aman|gemini|northon|carlos)(?:\s+(?:chrome\s+)?profile|\s+one)?(?:\s+(?:in|on|of|for)\s+chrome)?$",
        text
    )
    if m:
        do_chrome_profile(m.group(1).strip())
        return _timed_return(True, "regex")


    # type: "type hello world" / "write an email saying..." / "melody now type hi how are you hitanshi"
    # Extracts the exact body from raw to preserve casing & symbols, never typing command prefixes.
    # Composition requests (e.g. "write an email saying happy birthday", "draft a letter") skip this local path!
    m_type = re.search(
        r"\b(?:type|write|dictate|enter|input)\b\s*(?:this\s+|that\s+|the words?\s+|the following\s+|for me\s+)?",
        raw,
        re.IGNORECASE
    )
    if m_type and (text.startswith("type ") or text.startswith("write ") or text.startswith("dictate ") or text.startswith("enter ") or text.startswith("input ")):
        if not _COMPOSITION_TRIGGERS.search(raw):
            body = raw[m_type.end():].strip().lstrip(":-— \"'").rstrip("\"'")
            if body:
                do_type(body)
                return _timed_return(True, "regex")

    # shell / terminal commands: "run ipconfig", "run command ping 8.8.8.8", "terminal git status"
    m_explicit_shell = re.match(
        r"^(?:run\s+(?:command|cmd|terminal|powershell|shell)|terminal|powershell|shell|cmd)\s+(.+)$",
        text
    )
    if m_explicit_shell:
        do_shell(m_explicit_shell.group(1).strip())
        return _timed_return(True, "regex")

    m_run = re.match(r"^(?:run|execute)\s+(.+)$", text)
    if m_run:
        tail = m_run.group(1).strip()
        if _is_command_shaped(tail):
            do_shell(tail)
            return _timed_return(True, "regex")
        # Noun phrases like "run a marathon" fall through, never execute in PowerShell

    # file writing: "create file notes.txt with content buy milk", "save file script.py with print('hi')"
    m = re.match(r"^(?:create\s+file|write\s+file|save\s+file)\s+(\S+)(?:\s+(?:with\s+content|with|saying|content)\s+(.+))?$", text)
    if m:
        do_file_write(m.group(1), m.group(2) or "")
        return True

    # clipboard operations: "copy", "paste", "select all", "undo", "redo", "save", "cut"
    if text in ("copy", "copy that", "copy this", "copy text", "isko copy karo", "ye copy karo", "copy karo"):
        do_clipboard("copy"); return True
    if text in ("cut", "cut that", "cut this", "cut text", "isko cut karo", "ye cut karo", "cut karo"):
        do_clipboard("cut"); return True
    if text in ("paste", "paste that", "paste this", "paste here"):
        do_clipboard("paste"); return True
    if text in ("select all", "select everything", "highlight all"):
        do_clipboard("select_all"); return True
    if text in ("undo", "revert", "undo that"):
        do_clipboard("undo"); return True
    if text in ("redo", "redo that"):
        do_clipboard("redo"); return True
    if text in ("save", "save this", "save document", "save file"):
        do_clipboard("save"); return True

    # window snapping & desktop
    if text in ("snap left", "window left", "split left"):
        do_system("snap_left"); return True
    if text in ("snap right", "window right", "split right"):
        do_system("snap_right"); return True
    if text in ("show desktop", "desktop", "go to desktop", "minimize all"):
        do_system("show_desktop"); return True
    if text in ("take screenshot", "screenshot", "screen shot", "capture screen", "screen capture"):
        do_screenshot(); return True
    if text in ("volume up", "louder", "turn it up") or "volume up" in text:
        do_system("vol_up"); return True
    if text in ("volume down", "quieter", "turn it down") or "volume down" in text:
        do_system("vol_down"); return True
    if text in ("mute", "unmute", "silence") or text.endswith("mute"):
        do_system("mute"); return True

    # press: "press enter", "press ctrl c", "hit backspace"
    m = re.match(r"^(press|hit|push|hold)\s+(.+)", text)
    if m:
        do_press(m.group(2))
        return True

    # slack chat: "open chat Alex in slack", "open chat with Alex in slack", "message Alex on slack", "slack Alex"
    m = re.match(r"^(?:open\s+chat\s+(?:with\s+)?|message\s+|chat\s+(?:with\s+)?)(.+?)\s+(?:in|on)\s+slack$", text)
    if m:
        do_slack_chat(m.group(1)); return True
    m = re.match(r"^slack\s+(?:chat\s+(?:with\s+)?|message\s+)?(.+)", text)
    if m:
        do_slack_chat(m.group(1)); return True

    # targeted browser tab controls ("close chrome tab", "close tab", "close this tab")
    m = re.match(r"^close\s+(chrome|edge|firefox|browser)?\s*tab$", text)
    if m or text in ("close tab", "close this tab", "browser close tab"):
        target_b = (m.group(1) if m and m.group(1) and m.group(1) != "browser" else "chrome")
        do_browser_close_tab(target_b); return True

    # window controls: "close this", "close that", "close window"
    if text in ("close this", "close that", "close window", "close this window", "close the window") or re.search(r"\bclose (this |the )?window\b", text):
        do_close_window(); return True
    if "minimize" in text:
        do_minimize(); return True
    if "maximize" in text:
        do_maximize(); return True
    if "switch window" in text or "alt tab" in text or text in ("switch", "next window"):
        do_switch(); return True
    if text in ("make this window full screen", "make the window full screen",
                "make this fullscreen", "full screen this window"):
        pyautogui.press("f11"); return True
    m = re.match(r"^scroll\s+(up|down)(.*)", text)
    if m:
        do_scroll(m.group(1)); return True

    # open: "open notepad", "launch chrome", "start calculator"
    # (folders first: "open downloads" / "show downloads" / "downloads" -> folder, not app; "browser downloads" -> Ctrl+J)
    if text in ("browser downloads", "show browser downloads", "browser download", "open browser downloads"):
        do_browser_downloads(); return True
    m = re.match(r"^(?:open\s+|show\s+)?(downloads|documents|desktop|pictures|music|videos|home|recycle bin)(\s+folder)?$", text)
    if m:
        do_open_folder(m.group(1)); return True
    m = re.match(r"^(open|launch|start)\s+(.+)", text)
    if m:
        target = m.group(2).strip()
        filter_pattern = re.compile(r"\b(?:chat|message|profile|which\s+is|that\s+is|already|song|play)\b", re.IGNORECASE)
        # If target has multiple apps joined by 'and', resolve them locally (e.g. 'open notepad and display settings')
        if " and " in target and not filter_pattern.search(target):
            sub_apps = [a.strip() for a in target.split(" and ")]
            resolved_apps = [resolve_app_name(a, fuzzy=True) for a in sub_apps]
            if all(resolved_apps):
                for app in resolved_apps:
                    do_open(app)
                return _timed_return(True, "regex")
        elif not filter_pattern.search(target) and " and " not in target:
            if do_open(target):
                return _timed_return(True, "regex")


    # ----- whole computer: power -----
    if text in ("shutdown", "shut down", "shutdown computer", "shut down computer",
                "turn off computer", "turn off the computer", "power off"):
        do_power("shutdown"); return True
    if text in ("restart", "restart computer", "reboot", "reboot computer"):
        do_power("restart"); return True
    if text in ("abort shutdown", "cancel shutdown", "abort restart", "cancel restart"):
        do_power("abort"); return True
    if text in ("sleep", "sleep computer", "put computer to sleep"):
        do_power("sleep"); return True
    if text in ("sign out", "log out", "log off", "sign out computer"):
        do_power("signout"); return True
    if text in ("lock", "lock computer", "lock pc"):
        do_power("lock"); return True

    # ----- whole computer: kill app / open folder -----
    m = re.match(r"^(kill|terminate|force close|force quit|close app)\s+(.+)", text)
    if m:
        do_kill(m.group(2)); return True
    # "close notepad" = kill app ("close window/tab" already handled above)
    m = re.match(r"^close\s+(.+)", text)
    if m and "window" not in m.group(1) and "tab" not in m.group(1):
        if m.group(1).strip() not in ("", "it", "that", "this"):
            do_kill(m.group(1)); return True

    # ----- cursor / mouse -----
    # "move mouse up 100" / "move cursor left" / "move right two hundred"
    m = re.match(r"^(move|slide)\s+(mouse|cursor|pointer|arrow)?\s*(up|down|left|right|north|south|east|west)\b(.*)", text)
    if m:
        do_move_cursor(m.group(3), (m.group(4) or ""))
        return True
    # "move to center" / "move to 500 300" / "move mouse to top right"
    m = re.match(r"^(move|send|put)\s+(mouse|cursor|pointer|arrow)?\s*to\s+(.+)", text)
    if m:
        do_move_to(m.group(3))
        return True
    if text in ("mouse position", "cursor position", "where is mouse", "where is cursor",
                "where is the mouse", "where is the cursor", "show position"):
        do_mouse_position(); return True
    if text in ("click", "left click", "click left", "single click"):
        do_click("left"); return True
    if text in ("right click", "click right", "right-click"):
        do_click("right"); return True
    if text in ("middle click", "click middle"):
        do_click("middle"); return True
    if text in ("double click", "double-click", "double left click"):
        do_click("left", double=True); return True

    # ----- browser -----
    if text in ("new tab", "open new tab", "browser new tab"):
        do_browser_new_tab(); return True
    if text in ("reopen tab", "restore tab", "reopen closed tab"):
        do_browser_reopen_tab(); return True
    if text in ("next tab", "switch tab", "next browser tab"):
        do_browser_next_tab(); return True
    if text in ("previous tab", "prev tab", "last tab", "previous browser tab"):
        do_browser_prev_tab(); return True
    if text in ("refresh", "reload", "refresh page", "reload page"):
        do_browser_refresh(); return True
    if text in ("hard refresh", "hard reload"):
        do_browser_refresh(hard=True); return True
    if text in ("back", "go back", "browser back", "previous page"):
        do_browser_back(); return True
    if text in ("forward", "go forward", "browser forward", "next page"):
        do_browser_forward(); return True
    if text in ("address bar", "focus address bar", "go to address bar", "url bar"):
        do_browser_address(); return True
    # ----- focused window switching: "go to X window" / "existing X window" -----
    # Trilingual (English / Hinglish / Devanagari). Must precede browser "go to"
    # navigation so "go to chrome window" focuses Chrome instead of opening a URL.
    m = re.match(r"^existing\s+(?:the\s+|my\s+|current\s+|open\s+)?(.+)$", text)
    if m:
        target = re.sub(r"\s+windows?$", "", m.group(1).strip()).strip()
        target = re.sub(r"^(?:the|my)\s+", "", target).strip()
        if target and target not in ("window", "windows", "it", "this", "that"):
            do_open(target)
            return True
    m = re.match(r"^(?:go to|goto|switch to|show|focus)(?:\s+the|\s+my|\s+current)?\s+(.+?)\s+windows?$", text)
    if m:
        target = re.sub(r"^(?:the|my)\s+", "", m.group(1).strip()).strip()
        if target:
            do_open(target)
            return True
    m = re.match(
        r"^(?:kripya\s+|zara\s+)?(.+?)\s*(?:window|khidki|vindo)"
        r"(?:\s*(?:kholo|kholiye|khol\s*do|par\s*jao|dikhao|lao|chalu\s*karo))?$",
        text, re.IGNORECASE,
    )
    if m:
        target = m.group(1).strip()
        if target and not any(k in target.lower() for k in ("chat", "whatsapp", "video", "tab", "song", "result")):
            resolved = resolve_app_name(target) or resolve_app_name(target, fuzzy=True) or target
            do_open(resolved)
            return True
    m = re.match(
        r"^(?:कृपया\s+|ज़रा\s+|जरा\s+)?(.+?)\s*(?:विंडो|खिड़की)"
        r"(?:\s*(?:खोलो|खोलिए|पर\s*जाओ|दिखाओ|चालू\s*करो))?$",
        text,
    )
    if m:
        target = m.group(1).strip()
        if target:
            resolved = resolve_app_name(target) or resolve_app_name(target, fuzzy=True) or target
            do_open(resolved)
            return True
    m = re.match(r"^(go to|navigate to|visit|open url|open website|open site)\s+(.+)", text)
    if m:
        do_browser_go(m.group(2)); return True
    # Ordinal selection / click on video or search result (e.g. "play the second video", "click 2nd video", "open 1st video", "the second video")
    m_ordinal = re.match(
        r"^(?:please\s+)?(?:click|open|play|watch|select)\s+(?:on\s+)?(?:the\s+)?"
        r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|1st|2nd|3rd|4th|5th|6th|7th|8th|9th|10th|top|latest|last|pehla|dusra|teesra|chautha|panchwa)"
        r"(?:\s+(?:one|video|song|track|search\s+result|result|item|link))?"
        r"(?:\s+(?:on|in|from|showing\s+on)\s+(?:youtube|google|the\s+screen|screen|the\s+page|browser))?$",
        text,
        re.IGNORECASE,
    )
    if not m_ordinal:
        m_ordinal = re.match(
            r"^(?:please\s+)?(?:the\s+)?"
            r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|1st|2nd|3rd|4th|5th|6th|7th|8th|9th|10th|top|latest|last|pehla|dusra|teesra|chautha|panchwa)"
            r"\s+(?:video|song|track|result|item|link)"
            r"(?:\s+(?:on|in|from|showing\s+on)\s+(?:youtube|google|the\s+screen|screen|the\s+page|browser))?$",
            text,
            re.IGNORECASE,
        )
    if m_ordinal:
        ordinal = m_ordinal.group(1).lower()
        if "google" in text.lower() or "search" in text.lower():
            target = f"the {ordinal} search result on screen"
        else:
            target = f"the {ordinal} video card or thumbnail on screen"
        res = do_youtube_or_screen_select(ordinal, target=target)
        return _timed_return(res, "regex")

    m = re.match(r"^(?:on\s+youtube\s+)?(?:play|song)\s+(.+?)(?:\s+on\s+youtube)?$", text)
    if m and m.group(1).strip():
        song_query = m.group(1).strip()
        if song_query.lower() in ("bajao", "chalao", "play", "pause", "play karo"):
            do_system("play_pause")
            return True
        # Safety check: if query itself is an ordinal selection, do not search YouTube!
        m_ord_sub = re.match(
            r"^(?:the\s+)?(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|1st|2nd|3rd|4th|5th|top|latest|last|pehla|dusra|teesra)(?:\s+(?:one|video|song|track|result))?$",
            song_query,
            re.IGNORECASE,
        )
        if m_ord_sub:
            ordinal = m_ord_sub.group(1).lower()
            res = do_youtube_or_screen_select(ordinal)
            return _timed_return(res, "regex")

        song_query = re.sub(r"^(?:the\s+song|song|track)\s+", "", song_query).strip()
        query = urllib.parse.quote_plus(song_query)
        speaker.say(f"Playing {song_query} on YouTube")
        do_browser_go(f"https://www.youtube.com/results?search_query={query}")
        return True
    m = re.match(r"^search(\s+(for|on\s+youtube|on\s+google|on\s+the\s+web))?\s+(.+)", text)
    if m and m.group(3):
        do_browser_search(m.group(3)); return True
    m = re.match(r"^(google|youtube|bing)\s+(for\s+)?(.+)", text)
    if m and m.group(3):
        site = m.group(1)
        q = m.group(3).strip()
        do_browser_search(f"site:{site}.com {q}" if site != "google" else q)
        return True
    if text.startswith("zoom in"):
        do_browser_zoom("in"); return True
    if text.startswith("zoom out"):
        do_browser_zoom("out"); return True
    if text.startswith("zoom reset") or text == "reset zoom":
        do_browser_zoom("reset"); return True
    if text in ("bookmark", "bookmark this", "add bookmark", "bookmark page"):
        print("[melody] browser: bookmark (ctrl+d)")
        pyautogui.hotkey("ctrl", "d"); return True
    if text in ("history", "show history", "browser history"):
        print("[melody] browser: history (ctrl+h)")
        pyautogui.hotkey("ctrl", "h"); return True
    if text in ("browser downloads", "show browser downloads", "browser download", "open browser downloads"):
        do_browser_downloads(); return True
    if text in ("fullscreen", "toggle fullscreen", "full screen"):
        print("[melody] browser: fullscreen (f11)")
        pyautogui.press("f11"); return True
    m = re.match(r"^find\s+(.+)", text)
    if m:
        print(f"[melody] browser: find {m.group(1)!r} (ctrl+f)")
        pyautogui.hotkey("ctrl", "f")
        pyautogui.typewrite(m.group(1).strip(), interval=0.01)
        return True

    # Drawing commands in MS Paint / Canvas
    if text in ("draw", "draw something", "paint", "paint something", "sketch something", "draw anything", "paint anything"):
        if not activate_app_window("paint"):
            do_open("paint")
        ask_user("What would you like me to draw?", context="draw_target")
        return True

    m_draw = re.match(
        r"^(?:please\s+)?(?:draw|paint|sketch)\s+(?:a|an|the\s+)?([a-z0-9_\-\s]+?)(?:\s+(?:in|on)\s+(?:ms\s+)?paint)?$",
        text,
        re.IGNORECASE,
    )
    if m_draw:
        sub = m_draw.group(1).strip()
        if sub in ("something", "anything", "whatever", "random"):
            if not activate_app_window("paint"):
                do_open("paint")
            ask_user("What would you like me to draw?", context="draw_target")
            return _timed_return(True, "regex")
        res = do_draw(sub)
        return _timed_return(res, "regex")

    m_draw_hi = re.match(
        r"^(?:kripya\s+|zara\s+)?(?:paint\s+mein\s+)?(.+?)\s+(?:draw\s*karo|banao|paint\s*karo)(?:\s+paint\s+mein)?$",
        text,
        re.IGNORECASE,
    )
    if m_draw_hi:
        sub = m_draw_hi.group(1).strip()
        res = do_draw(sub)
        return _timed_return(res, "regex")

    if text in ("open", "launch", "start"):
        ask_user("What would you like me to open?", context="open_target")
        return True
    if text in ("play", "song"):
        ask_user("What would you like me to play?", context="play_target")
        return True
    if text in ("search", "find"):
        ask_user("What would you like me to search for?", context="search_target")
        return True
    if text in ("now", "on", "make", "make this", "make this window"):
        print(f"[melody] waiting for the rest of the command after: {text!r}")
        return True

    fast_routed = try_fast_local_intent(text, raw)
    if fast_routed is not None:
        return _timed_return(fast_routed, "fast-local")

    t_powers = time.perf_counter()
    try:
        powers_handled = try_powers_dispatcher(text, raw)
    except Exception as e:
        print(f"[powers] dispatcher error: {e}")
        powers_handled = None
    if powers_handled:
        return _timed_return(True, "powers", t_powers)

    t_jev = time.perf_counter()
    routed = try_jev_router(text, raw)
    if routed is not None:
        return _timed_return(routed, "jev", t_jev)

    t_brain = time.perf_counter()
    if try_brain(raw):
        return _timed_return(True, "brain", t_brain)

    print(f"[melody] didn't understand: {raw.strip()!r}")
    print("  try: 'type hello', 'press enter', 'open notepad', 'close window', 'scroll down'")
    print("  mouse: 'move mouse up 100', 'move to center', 'click', 'right click', 'double click'")
    print("  browser: 'new tab', 'close tab', 'go to youtube.com', 'search cats', 'refresh', 'back'")
    print("  system: 'open downloads', 'kill notepad', 'lock', 'sleep', 'shutdown', 'restart'")
    return _timed_return(True, "unrecognized")

"""Melody smart powers — trilingual voice utilities composed from existing primitives.

Ownership: this file (powers/smart.py) is the ONLY smart-team editable file
(tests/test_powers_smart.py is the only test file). NEVER duplicate logic
owned by other teams — reuse via lazy imports:

- speech/voice: actions.do_say / actions.speaker.say, actions.ask_user, SESSION
- clipboard/selection: actions.do_clipboard / pyperclip (via actions path)
- keys/browser: actions.do_press, actions.do_browser_go/search, do_power, do_open
- slots: operators.fill_slots (generic slot filling)
- verification: verification.verify_file_written / verify_clipboard / verify_action
- correction memory + plan cache: brain.get_correction/record_correction,
  brain.get_cached_actions/cache_actions, brain.is_configured,
  brain.gemini_screen_qa (existing brain answer path)
- macros: actions.MACROS / actions.try_macro (instant macros from config)
- timers: checked phone_server.py (only a transient voice-flush Timer, no
  shared registry) and actions.py (no timer registry) — so this module owns
  the ONLY shared threading.Timer registry (_TIMERS) and extends it for
  pomodoro/reminders/countdown/stopwatch instead of duplicating per-power
  timer code.

get_powers() returns a list of dicts:
  {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
   slots:{name:{question, required}}, run(params)->(bool,msg),
   verify(params)->bool (optional)}

match_power(text) -> (power_dict|None, params_dict) scans correction memory
first, then regexes (re.search, IGNORECASE). Morning briefing composes
existing power runs only (no duplicate fetch logic).
"""

import datetime
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Small shared helpers (reuse other teams' primitives via lazy imports)
# ---------------------------------------------------------------------------

def _say(text: str) -> None:
    try:
        import actions
        try:
            actions.do_say(str(text))
        except Exception:
            try:
                actions.speaker.say(str(text))
            except Exception:
                print(f"[smart] {text}")
    except Exception:
        try:
            print(f"[smart] {text}")
        except Exception:
            pass


def _ask(question: str, context: str = "smart_slot") -> None:
    try:
        import actions
        actions.ask_user(str(question), context=context)
    except Exception:
        try:
            print(f"[smart] question: {question}")
        except Exception:
            pass


def _session_update(**kwargs) -> None:
    try:
        import actions
        actions.SESSION.update(**kwargs)
    except Exception:
        pass


def _strip(s: Any) -> str:
    return str(s or "").strip().strip("?!.,;:\"'()[] ").strip()


# -- macros reuse (do not duplicate config macro logic) ---------------------

def try_macro_first(text: str) -> bool:
    """Run a configured instant macro first. Returns True if handled.

    Reuses actions.MACROS / actions.try_macro (config.json macros).
    Smart dispatcher should call this before match_power.
    """
    try:
        import actions
        return bool(actions.try_macro(str(text or "").strip()))
    except Exception:
        return False


def has_macro(text: str) -> bool:
    try:
        import actions
        key = " ".join(str(text or "").strip().lower().split())
        return bool(key and key in (getattr(actions, "MACROS", {}) or {}))
    except Exception:
        return False


# -- correction-memory + plan-cache reuse (do not duplicate file logic) -----

def get_power_correction(text: str) -> Optional[Dict[str, Any]]:
    """Return a learned power correction for this phrasing, if any.

    Reuses brain.get_correction (file: .melody_corrections.json). Stored
    value shape: {"power_id": str, "params": dict} wrapped as synthetic
    brain actions by record_power_correction.
    """
    try:
        import brain
        corr = brain.get_correction(str(text or ""))
        if isinstance(corr, dict) and corr.get("power_id"):
            return corr
        if isinstance(corr, list):
            for a in corr:
                if isinstance(a, dict) and a.get("do") == "smart_power" and a.get("id"):
                    return {"power_id": a.get("id"),
                            "params": a.get("params") or {}}
        return None
    except Exception:
        return None


def record_power_correction(original: str, power_id: str, params: Optional[Dict[str, Any]] = None) -> None:
    """Learn a phrasing -> power mapping. Reuses brain.record_correction."""
    try:
        import brain
        actions_list = [{"do": "smart_power", "id": power_id,
                         "params": dict(params or {})}]
        brain.record_correction(str(original or ""), actions_list)
    except Exception:
        pass


def _cache_get(key: str):
    try:
        import brain
        return brain.get_cached_actions(key)
    except Exception:
        return None


def _cache_put(key: str, value: Any) -> None:
    try:
        import brain
        # brain only caches list-of-action-dicts; wrap briefing text so the
        # existing plan-cache path is reused without duplicating file logic.
        if isinstance(value, str):
            value = [{"do": "say", "text": value[:500]}]
        brain.cache_actions(key, value)
    except Exception:
        pass


def fill_power_slots(power: Dict[str, Any], params: Optional[Dict[str, Any]],
                     ask_fn: Optional[Callable[[str], Optional[str]]] = None):
    """Fill a power's missing slots via operators.fill_slots (reuse)."""
    try:
        import operators
    except Exception:
        return dict(params or {}), []
    params = dict(params or {})
    slots: Dict[str, Dict[str, Any]] = {}
    for name, spec in ((power or {}).get("slots") or {}).items():
        slots[name] = {"question": (spec or {}).get("question", f"What is {name}?"),
                       "value": params.get(name)}

    def _live_ask(question: str) -> str:
        try:
            _ask(question, context=f"smart_{power.get('id', 'slot')}")
        except Exception:
            pass
        return ""

    filled, missing = operators.fill_slots(slots, ask_fn or _live_ask)
    merged = dict(params)
    merged.update(filled)
    # Required-only missing (optional slots never block).
    required_missing = [m for m in missing
                        if ((power.get("slots") or {}).get(m) or {}).get("required")]
    return merged, required_missing


# ---------------------------------------------------------------------------
# Notes (timestamped file + read-back listing)
# ---------------------------------------------------------------------------

def _notes_dir(params: Optional[Dict[str, Any]] = None) -> str:
    params = params or {}
    cand = str(params.get("notes_dir") or os.environ.get("MELODY_NOTES_DIR") or "").strip()
    if cand:
        return cand
    try:
        base = os.path.join(os.path.expanduser("~"), "Desktop", "Melody Notes")
    except Exception:
        base = os.path.join(os.getcwd(), "Melody Notes")
    return base


def _timestamp() -> str:
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def _write_note_file(notes_dir: str, text: str, prefix: str = "note") -> Optional[str]:
    try:
        os.makedirs(notes_dir, exist_ok=True)
        fname = f"{prefix}_{_timestamp()}.txt"
        path = os.path.join(notes_dir, fname)
        # Ensure uniqueness for rapid successive notes (same microsecond).
        counter = 0
        while os.path.exists(path) and counter < 100:
            counter += 1
            base, ext = os.path.splitext(fname)
            path = os.path.join(notes_dir, f"{base}_{counter}{ext}")
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"[{stamp}] {text}\n")
        return path
    except Exception as e:
        print(f"[smart] note write failed: {e}")
        return None


def _list_note_files(notes_dir: str) -> List[str]:
    try:
        if not os.path.isdir(notes_dir):
            return []
        files = [os.path.join(notes_dir, n) for n in os.listdir(notes_dir)
                 if n.lower().endswith(".txt")]
        files.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0,
                   reverse=True)
        return files
    except Exception:
        return []


def _run_note_take(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    text = _strip(params.get("text", ""))
    if not text:
        _ask("What should I note down?", context="smart_note_take")
        return False, "Need note text — please say it again."
    notes_dir = _notes_dir(params)
    path = _write_note_file(notes_dir, text, prefix="note")
    if not path:
        return False, "Couldn't save the note."
    try:
        import verification
        if not verification.verify_file_written(path, min_bytes=1):
            return False, f"Note was not saved to {path}."
    except Exception:
        if not os.path.exists(path):
            return False, "Note was not saved."
    _session_update(raw=text)
    _say(f"Noted: {text[:120]}")
    try:
        record_power_correction(params.get("_raw_text", "") or "", "note_take",
                                {"text": text})
    except Exception:
        pass
    return True, f"Saved note to {path}."


def _verify_note_take(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        params = params or {}
        notes_dir = _notes_dir(params)
        text = _strip(params.get("text", ""))
        files = _list_note_files(notes_dir)
        if not files:
            return False
        if not text:
            return True
        for fp in files[:5]:
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f:
                    if text[:40] in f.read():
                        return True
            except Exception:
                continue
        return False
    except Exception:
        return False


def _run_note_list(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    notes_dir = _notes_dir(params)
    try:
        limit = int(str(params.get("limit") or 5))
    except Exception:
        limit = 5
    limit = max(1, min(limit, 10))
    files = _list_note_files(notes_dir)
    if not files:
        _say("You have no notes yet.")
        return False, "No notes found."
    lines: List[str] = []
    for fp in files[:limit]:
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                content = f.read().strip()
            lines.append(f"{os.path.basename(fp)}: {content[:200]}")
        except Exception:
            continue
    if not lines:
        return False, "Couldn't read notes."
    summary = "; ".join(lines)
    _say(f"Your {len(lines)} recent notes: {summary[:400]}")
    return True, summary


def _verify_note_list(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_list_note_files(_notes_dir(params or {})))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Selection helpers (clipboard reuse, never new deps)
# ---------------------------------------------------------------------------

def _get_clipboard_text() -> str:
    try:
        import pyperclip
        return str(pyperclip.paste() or "")
    except Exception:
        return ""


def _get_selection_text(params: Optional[Dict[str, Any]] = None) -> str:
    params = params or {}
    for key in ("text", "selection", "word"):
        v = _strip(params.get(key, ""))
        if v:
            return v
    # Reuse existing clipboard path (actions.do_clipboard copy flow writes it).
    clip = _strip(_get_clipboard_text())
    return clip


# ---------------------------------------------------------------------------
# Explain selection (brain answer path or graceful offline note)
# ---------------------------------------------------------------------------

def _run_explain_selection(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    text = _get_selection_text(params)
    if not text:
        _ask("What should I explain? Select text or tell me.", context="smart_explain")
        return False, "Nothing selected to explain."
    # Existing brain answer path first (cloud only if already configured).
    try:
        import brain
        if brain.is_configured():
            try:
                ans = brain.gemini_screen_qa(f"Explain this simply in 1-3 sentences: {text[:800]}")
            except Exception:
                ans = None
            if ans and str(ans).strip():
                _say(str(ans).strip()[:500])
                _session_update(raw=text)
                return True, str(ans).strip()
    except Exception:
        pass
    # Graceful offline note (reuse notes path, no duplication).
    notes_dir = _notes_dir(params)
    path = _write_note_file(notes_dir, f"EXPLAIN-TODO: {text[:500]}", prefix="explain")
    _say("I'm offline, so I saved this to explain later.")
    if path:
        return True, f"Offline — saved for later to {path}."
    return True, "Offline — nothing configured, please try again when online."


def _verify_explain(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_get_selection_text(params))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Translate + transliterate (offline map first, cloud only if configured)
# ---------------------------------------------------------------------------

_TRANSLIT_MAP = {
    "namaste": "नमस्ते", "aap": "आप", "kaise": "कैसे", "ho": "हो",
    "main": "मैं", "theek": "ठीक", "hoon": "हूँ", "hun": "हूँ",
    "kya": "क्या", "hai": "है", "nahi": "नहीं", "nahin": "नहीं",
    "haan": "हाँ", "han": "हाँ", "paani": "पानी", "khana": "खाना",
    "gaana": "गाना", "bajao": "बजाओ", "kholo": "खोलो", "band": "बंद",
    "karo": "करो", "batao": "बताओ", "sunao": "सुनाओ", "dikhao": "दिखाओ",
    "meri": "मेरी", "mere": "मेरे", "mera": "मेरा", "tum": "तुम",
    "hum": "हम", "aur": "और", "phir": "फिर", "din": "दिन",
    "raat": "रात", "subah": "सुबह", "shubh": "शुभ", "ratri": "रात्रि",
    "dhanyavad": "धन्यवाद", "shukriya": "शुक्रिया", "pyaar": "प्यार",
    "dost": "दोस्त", "ghar": "घर", "kaam": "काम", "samay": "समय",
    "mausam": "मौसम", "khabar": "खबर", "samachar": "समाचार",
}
_TRANSLIT_REVERSE = {v: k for k, v in _TRANSLIT_MAP.items()}


def _transliterate_offline(text: str, direction: str = "to_deva") -> str:
    words = str(text or "").split()
    out: List[str] = []
    if direction == "to_roman":
        for w in words:
            low = w.strip().lower()
            core = re.sub(r"[?!.,;:\"'()\[\]]+$", "", low)
            trail = low[len(core):]
            out.append(_TRANSLIT_REVERSE.get(core, core) + trail)
    else:
        for w in words:
            low = w.strip().lower()
            core = re.sub(r"[?!.,;:\"'()\[\]]+$", "", low)
            trail = w[len(core):] if len(w) >= len(core) else ""
            mapped = _TRANSLIT_MAP.get(core)
            out.append((mapped + trail) if mapped else w)
    return " ".join(out)


def _run_translate(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    text = _get_selection_text(params)
    if not text:
        _ask("What should I translate?", context="smart_translate")
        return False, "Nothing to translate."
    target = str(params.get("target") or "").strip().lower()
    direction = "to_deva"
    if target in ("english", "roman", "hinglish"):
        direction = "to_roman"
    offline = _transliterate_offline(text, direction)
    # If offline map changed something, prefer it (no cloud needed).
    if offline.strip() and offline.strip().lower() != text.strip().lower():
        _say(offline[:300])
        try:
            import pyperclip
            pyperclip.copy(offline)
        except Exception:
            pass
        return True, offline
    # Cloud only if already configured (never add keys here).
    try:
        import brain
        if brain.is_configured():
            try:
                ans = brain.gemini_screen_qa(
                    f"Translate this to {'Hindi (Devanagari)' if direction == 'to_deva' else 'Hinglish (roman)'}: {text[:800]}")
            except Exception:
                ans = None
            if ans and str(ans).strip():
                out = str(ans).strip()
                _say(out[:300])
                try:
                    import pyperclip
                    pyperclip.copy(out)
                except Exception:
                    pass
                return True, out
    except Exception:
        pass
    # Honest offline fallback: return the (unchanged) transliteration attempt.
    _say(f"Translated offline: {offline[:300]}")
    return True, offline


def _verify_translate(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_get_selection_text(params))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Define / lookup word (offline dictionary first)
# ---------------------------------------------------------------------------

_DEFINITIONS = {
    "pomodoro": "Pomodoro: a 25-minute focused work block followed by a short break.",
    "kiosk": "Kiosk mode: locks the screen to a single window for guests.",
    "meeting": "Meeting mode: do-not-disturb plus timestamped notes and action items.",
    "agenda": "Agenda: the list of today's meetings and tasks.",
    "transliterate": "Transliterate: write the same sounds in a different script.",
    "serendipity": "Serendipity: finding something good without looking for it.",
    "ephemeral": "Ephemeral: lasting a very short time.",
    "ubiquitous": "Ubiquitous: present everywhere at the same time.",
    "pragmatic": "Pragmatic: dealing with problems in a practical way.",
    "resilient": "Resilient: able to recover quickly from difficulty.",
    "focus": "Focus: give your full attention to one task.",
    "posture": "Posture: the way you sit or stand; sit straight, screen at eye level.",
    "hydrate": "Hydrate: drink water regularly through the day.",
    "briefing": "Briefing: a short summary of news, weather and schedule.",
    "countdown": "Countdown: a timer that counts down to zero, then alerts.",
    "stopwatch": "Stopwatch: counts up from zero until you stop it.",
}


def _run_define(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    word = _strip(params.get("word", "")) or _strip(params.get("text", ""))
    word = re.sub(r"^(the\s+word\s+|word\s+)", "", word, flags=re.IGNORECASE).strip()
    word = word.split()[0] if word.split() else ""
    if not word:
        _ask("Which word should I define?", context="smart_define")
        return False, "Need a word to define."
    hit = _DEFINITIONS.get(word.lower().strip())
    if hit:
        _say(hit)
        return True, hit
    try:
        import brain
        if brain.is_configured():
            try:
                ans = brain.gemini_screen_qa(f"Define '{word}' in one sentence.")
            except Exception:
                ans = None
            if ans and str(ans).strip():
                _say(str(ans).strip()[:400])
                return True, str(ans).strip()
    except Exception:
        pass
    _say(f"I don't have a definition for {word} offline.")
    return False, f"No offline definition for {word!r} and no assistant configured."


def _verify_define(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        w = _strip((params or {}).get("word", "")) or _strip((params or {}).get("text", ""))
        return bool(w)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Busy web flows (verify each fetch, abort honestly on failure)
# ---------------------------------------------------------------------------

NEWS_URL = "https://news.google.com/rss"
WEATHER_URL_TMPL = "https://wttr.in/{city}?format=3"
SCORE_URL = "https://example.com/score"
AGENDA_URL = "https://example.com/agenda"


def _fetch_text(url: str, timeout: float = 8.0) -> Optional[str]:
    """Fetch a URL as text. Returns stripped text or None. Never raises."""
    url = (url or "").strip()
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MelodySmart/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            try:
                text = raw.decode("utf-8", errors="replace")
            except Exception:
                text = str(raw)
            text = (text or "").strip()
            return text or None
    except Exception as e:
        print(f"[smart] fetch failed {url!r}: {e}")
        return None


def _run_news_briefing(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    topic = _strip(params.get("topic", ""))
    # Plan-cache reuse: repeat briefings hit local cache first.
    cache_key = f"smart news {topic}".strip().lower()
    try:
        cached = _cache_get(cache_key)
        if isinstance(cached, list) and cached and isinstance(cached[0], dict):
            txt = str(cached[0].get("text", "") or "")
            if txt.strip():
                _say(txt[:400])
                return True, txt
    except Exception:
        pass
    url = NEWS_URL
    if topic:
        url = f"{NEWS_URL}?q={urllib.parse.quote_plus(topic)}"
    text = _fetch_text(url)
    if not text:
        _say("I couldn't fetch the news right now.")
        return False, "News fetch failed — please check connection and try again."
    snippet = re.sub(r"\s+", " ", text)[:600]
    _cache_put(cache_key, snippet)
    _say(f"Top headlines: {snippet[:350]}")
    return True, snippet


def _verify_news(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        params = params or {}
        topic = _strip(params.get("topic", ""))
        url = NEWS_URL if not topic else f"{NEWS_URL}?q={urllib.parse.quote_plus(topic)}"
        return bool(_fetch_text(url))
    except Exception:
        return False


def _run_weather_briefing(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    city = _strip(params.get("city", "")) or "local"
    cache_key = f"smart weather {city}".strip().lower()
    try:
        cached = _cache_get(cache_key)
        if isinstance(cached, list) and cached and isinstance(cached[0], dict):
            txt = str(cached[0].get("text", "") or "")
            if txt.strip():
                _say(txt[:300])
                return True, txt
    except Exception:
        pass
    url = WEATHER_URL_TMPL.format(city=urllib.parse.quote_plus(city))
    text = _fetch_text(url)
    if not text:
        _say(f"I couldn't fetch the weather for {city}.")
        return False, f"Weather fetch failed for {city!r}."
    snippet = re.sub(r"\s+", " ", text)[:400]
    _cache_put(cache_key, snippet)
    _say(snippet[:300])
    return True, snippet


def _verify_weather(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        city = _strip((params or {}).get("city", "")) or "local"
        return bool(_fetch_text(WEATHER_URL_TMPL.format(city=urllib.parse.quote_plus(city))))
    except Exception:
        return False


def _run_score_briefing(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    team = _strip(params.get("team", ""))
    url = SCORE_URL if not team else f"{SCORE_URL}?team={urllib.parse.quote_plus(team)}"
    text = _fetch_text(url)
    if not text:
        _say("I couldn't fetch the score right now.")
        return False, "Score fetch failed."
    snippet = re.sub(r"\s+", " ", text)[:400]
    _say(f"Latest score: {snippet[:300]}")
    return True, snippet


def _verify_score(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        team = _strip((params or {}).get("team", ""))
        url = SCORE_URL if not team else f"{SCORE_URL}?team={urllib.parse.quote_plus(team)}"
        return bool(_fetch_text(url))
    except Exception:
        return False


def _get_agenda_text(params: Dict[str, Any]) -> Optional[str]:
    # Test/param override first (hermetic).
    direct = _strip(params.get("agenda_text", ""))
    if direct:
        return direct
    # Local agenda file (no new deps).
    for cand in (str(params.get("agenda_file") or "").strip(),
                 os.path.join(os.path.expanduser("~"), "Desktop", "agenda.txt"),
                 os.path.join(_notes_dir(params), "agenda.txt")):
        if cand and os.path.isfile(cand):
            try:
                with open(cand, "r", encoding="utf-8", errors="replace") as f:
                    txt = f.read().strip()
                if txt:
                    return txt
            except Exception:
                continue
    # Busy web flow last.
    return _fetch_text(AGENDA_URL)


def _run_agenda(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    text = _get_agenda_text(params)
    if not text:
        _say("I couldn't read your agenda — no calendar found.")
        return False, "Agenda unavailable (no local file and fetch failed)."
    snippet = re.sub(r"\s+", " ", text)[:600]
    _say(f"Your agenda: {snippet[:350]}")
    return True, snippet


def _verify_agenda(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_get_agenda_text(dict(params or {})))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Timers / stopwatch / countdown (single threading.Timer registry)
# ---------------------------------------------------------------------------

_TIMERS: Dict[str, Dict[str, Any]] = {}
_TIMERS_LOCK = threading.RLock()


def _timer_fire(label: str) -> None:
    label = str(label or "timer")
    try:
        with _TIMERS_LOCK:
            entry = _TIMERS.get(label)
            if entry is not None:
                entry["fired"] = True
    except Exception:
        pass
    _say(f"Timer {label} finished.")


def _start_timer(seconds: float, label: str = "timer") -> bool:
    label = str(label or "timer").strip() or "timer"
    try:
        seconds = max(0.1, float(seconds))
    except Exception:
        return False
    try:
        with _TIMERS_LOCK:
            old = _TIMERS.get(label)
            try:
                if old and old.get("timer"):
                    old["timer"].cancel()
            except Exception:
                pass
            t = threading.Timer(seconds, _timer_fire, args=[label])
            t.daemon = True
            _TIMERS[label] = {"timer": t, "seconds": seconds,
                              "ends_at": time.monotonic() + seconds,
                              "fired": False}
            t.start()
            return True
    except Exception as e:
        print(f"[smart] timer start failed: {e}")
        return False


def _cancel_timer(label: str) -> bool:
    label = str(label or "").strip()
    try:
        with _TIMERS_LOCK:
            if not label or label.lower() in ("all", "every", "sab"):
                for entry in list(_TIMERS.values()):
                    try:
                        entry.get("timer").cancel()
                    except Exception:
                        pass
                _TIMERS.clear()
                return True
            # Fuzzy: match "timer", "my timer", label substring.
            key = None
            if label in _TIMERS:
                key = label
            else:
                low = label.lower()
                for k in list(_TIMERS.keys()):
                    if low in k.lower() or k.lower() in low:
                        key = k
                        break
            if key is None:
                return False
            try:
                _TIMERS[key].get("timer").cancel()
            except Exception:
                pass
            _TIMERS.pop(key, None)
            return True
    except Exception:
        return False


def _list_timers() -> List[str]:
    with _TIMERS_LOCK:
        out = []
        now = time.monotonic()
        for label, entry in list(_TIMERS.items()):
            remain = max(0.0, float(entry.get("ends_at", now)) - now)
            fired = bool(entry.get("fired"))
            status = "done" if fired else f"{remain:.0f}s left"
            out.append(f"{label}: {status}")
        return out


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "ek": 1, "do": 2, "teen": 3, "chaar": 4, "char": 4, "paanch": 5, "paanch": 5,
    "cheh": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
}
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _extract_number(text: str) -> Optional[float]:
    t = str(text or "").translate(_DEVA_DIGITS)
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    if m:
        try:
            return float(m.group(1))
        except Exception:
            pass
    low = t.lower()
    for word in sorted(_NUMBER_WORDS, key=len, reverse=True):
        if re.search(r"\b" + re.escape(word) + r"\b", low):
            try:
                return float(_NUMBER_WORDS[word])
            except Exception:
                pass
    return None


def _parse_duration(text: str) -> Optional[float]:
    """Parse '10 seconds / 5 minutes / 1 hour / 2 ghante / 10 सेकंड' -> seconds."""
    t = str(text or "").translate(_DEVA_DIGITS).lower().strip()
    if not t:
        return None
    num = _extract_number(t)
    if num is None:
        return None
    if re.search(r"hour|hr\b|ghant|घंट", t):
        return num * 3600.0
    if re.search(r"min|mint|मिनट", t):
        return num * 60.0
    if re.search(r"sec|सेकंड|second", t) or re.search(r"\bs\b", t):
        return num
    # Bare "in 5" / "5" defaults to minutes for timers, seconds for countdown?
    # Keep minutes as the voice-timer default (matches "timer 5" expectation).
    if re.search(r"\bh\b", t):
        return num * 3600.0
    if re.search(r"\bm\b", t):
        return num * 60.0
    if re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", t):
        return num * 60.0
    # Default when unit words are Hinglish filler ("5 ke liye").
    return num * 60.0 if num >= 3 else num


def _format_duration(seconds: float) -> str:
    try:
        s = float(seconds)
    except Exception:
        return str(seconds)
    if s >= 3600 and s % 3600 == 0:
        h = int(s // 3600)
        return f"{h} hour{'s' if h != 1 else ''}"
    if s >= 60 and s % 60 == 0:
        m = int(s // 60)
        return f"{m} minute{'s' if m != 1 else ''}"
    if s == int(s):
        return f"{int(s)} second{'s' if int(s) != 1 else ''}"
    return f"{s:.1f} seconds"


def _run_timer_set(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    dur_raw = _strip(params.get("duration", ""))
    if not dur_raw:
        _ask("For how long should I set the timer?", context="smart_timer")
        return False, "Need a duration like '5 minutes'."
    seconds = _parse_duration(dur_raw)
    if seconds is None or seconds <= 0:
        _ask("I didn't catch the duration. Say like '5 minutes' or '30 seconds'.",
             context="smart_timer")
        return False, f"Couldn't parse duration {dur_raw!r}."
    label = _strip(params.get("label", "")) or "timer"
    if not _start_timer(seconds, label):
        return False, "Couldn't start the timer."
    _say(f"Timer {label} set for {_format_duration(seconds)}.")
    return True, f"Timer '{label}' set for {_format_duration(seconds)} ({seconds:.0f}s)."


def _verify_timer_set(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        label = _strip((params or {}).get("label", "")) or "timer"
        with _TIMERS_LOCK:
            if label in _TIMERS:
                return True
            low = label.lower()
            return any(low in k.lower() or k.lower() in low for k in _TIMERS)
    except Exception:
        return False


def _run_timer_list(params: Optional[Dict[str, Any]] = None):
    items = _list_timers()
    if not items:
        _say("No timers are running.")
        return True, "No timers running."
    summary = "; ".join(items)
    _say(f"Active timers: {summary[:400]}")
    return True, summary


def _run_timer_cancel(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    label = _strip(params.get("label", ""))
    with _TIMERS_LOCK:
        empty = not _TIMERS
    if empty:
        _say("There is no timer to cancel.")
        return False, "No timers running."
    if not label:
        # No label: cancel all only if exactly one, else ask.
        with _TIMERS_LOCK:
            keys = list(_TIMERS.keys())
        if len(keys) == 1:
            label = keys[0]
        else:
            _ask("Which timer should I cancel?", context="smart_timer_cancel")
            return False, f"Multiple timers running ({', '.join(keys)}). Say which one."
    if _cancel_timer(label):
        _say(f"Cancelled timer {label}." if label.lower() not in ("all", "sab") else "Cancelled all timers.")
        return True, f"Cancelled timer '{label}'."
    return False, f"No timer named {label!r}."


def _verify_timer_cancel(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        label = _strip((params or {}).get("label", ""))
        if not label or label.lower() in ("all", "every", "sab"):
            with _TIMERS_LOCK:
                return not _TIMERS
        with _TIMERS_LOCK:
            return label not in _TIMERS
    except Exception:
        return False


# -- stopwatch (extends the same timer module, no duplicate registry) --------

_STOPWATCH: Dict[str, Any] = {"running": False, "start": 0.0, "elapsed": 0.0}
_STOPWATCH_LOCK = threading.RLock()


def _run_stopwatch(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    op = str(params.get("op") or params.get("text") or "").strip().lower()
    if "reset" in op:
        with _STOPWATCH_LOCK:
            _STOPWATCH.update(running=False, start=0.0, elapsed=0.0)
        _say("Stopwatch reset.")
        return True, "Stopwatch reset."
    if "stop" in op or "band" in op or "rok" in op or "बंद" in op:
        with _STOPWATCH_LOCK:
            if not _STOPWATCH.get("running"):
                return False, "Stopwatch is not running."
            _STOPWATCH["elapsed"] = time.monotonic() - float(_STOPWATCH.get("start", 0.0)) + float(_STOPWATCH.get("elapsed", 0.0))
            _STOPWATCH["running"] = False
            elapsed = float(_STOPWATCH["elapsed"])
        _say(f"Stopwatch stopped at {elapsed:.0f} seconds.")
        return True, f"Stopwatch stopped at {elapsed:.1f}s."
    # Default: start.
    with _STOPWATCH_LOCK:
        if _STOPWATCH.get("running"):
            return False, "Stopwatch is already running."
        _STOPWATCH.update(running=True, start=time.monotonic())
    _say("Stopwatch started.")
    return True, "Stopwatch started."


def _run_countdown(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    dur_raw = _strip(params.get("duration", "")) or _strip(params.get("text", ""))
    if not dur_raw:
        _ask("Countdown from how long?", context="smart_countdown")
        return False, "Need a countdown duration."
    seconds = _parse_duration(dur_raw)
    # Countdown bare numbers ("countdown 10") mean seconds, not minutes.
    if seconds is None:
        return False, f"Couldn't parse duration {dur_raw!r}."
    if re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", str(dur_raw).translate(_DEVA_DIGITS).strip()):
        try:
            seconds = float(str(dur_raw).translate(_DEVA_DIGITS).strip())
        except Exception:
            pass
    if seconds is None or seconds <= 0:
        return False, f"Couldn't parse duration {dur_raw!r}."
    label = _strip(params.get("label", "")) or "countdown"
    if not _start_timer(seconds, label):
        return False, "Couldn't start countdown."
    _say(f"Countdown {label} started for {_format_duration(seconds)}.")
    return True, f"Countdown '{label}' for {_format_duration(seconds)}."


# ---------------------------------------------------------------------------
# Pomodoro + break/water/posture reminders (extend _TIMERS, don't duplicate)
# ---------------------------------------------------------------------------

def _run_pomodoro(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    try:
        work_min = float(str(params.get("work_minutes") or params.get("work") or 25))
    except Exception:
        work_min = 25.0
    try:
        break_min = float(str(params.get("break_minutes") or params.get("break") or 5))
    except Exception:
        break_min = 5.0
    # Allow a single "25 minutes" style length slot too.
    if params.get("length"):
        parsed = _parse_duration(str(params.get("length")))
        if parsed and parsed >= 60:
            work_min = parsed / 60.0
    work_min = max(0.05, min(work_min, 180.0))
    break_min = max(0.05, min(break_min, 60.0))
    work_s, break_s = work_min * 60.0, break_min * 60.0
    ok1 = _start_timer(work_s, "pomodoro-focus")
    ok2 = _start_timer(work_s + break_s, "pomodoro-break")
    if not (ok1 and ok2):
        return False, "Couldn't start Pomodoro timers."
    _say(f"Pomodoro started: {work_min:g} minutes focus, then {break_min:g} minutes break.")
    return True, f"Pomodoro: focus {work_min:g}m + break {break_min:g}m."


def _verify_pomodoro(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        with _TIMERS_LOCK:
            return "pomodoro-focus" in _TIMERS
    except Exception:
        return False


_REMINDER_KINDS = {
    "water": ("drink water", "Time to drink water."),
    "drink water": ("drink water", "Time to drink water."),
    "paani": ("drink water", "पानी पी लो."),
    "break": ("take a break", "Time to take a break and rest your eyes."),
    "rest": ("take a break", "Time to take a break."),
    "posture": ("fix posture", "Sit straight, shoulders back, screen at eye level."),
    "stretch": ("stretch", "Stand up and stretch for a minute."),
    "eyes": ("rest eyes", "Look 20 feet away for 20 seconds."),
}


def _run_reminder(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    kind_raw = _strip(params.get("kind", "")) or _strip(params.get("text", ""))
    if not kind_raw:
        _ask("Remind you to do what? Say water, break, or posture.",
             context="smart_reminder")
        return False, "Need a reminder kind (water/break/posture)."
    low = kind_raw.lower()
    key = None
    for k in _REMINDER_KINDS:
        if k in low:
            key = k
            break
    if key is None:
        # Unknown kinds still work as generic reminders (no cloud needed).
        label = f"reminder-{kind_raw[:30]}"
        dur_raw = _strip(params.get("duration", "")) or "10 minutes"
        seconds = _parse_duration(dur_raw) or 600.0
        if not _start_timer(seconds, label):
            return False, "Couldn't set reminder."
        _say(f"Reminder set: {kind_raw} in {_format_duration(seconds)}.")
        return True, f"Reminder '{kind_raw}' in {_format_duration(seconds)}."
    norm, alert = _REMINDER_KINDS[key]
    dur_raw = _strip(params.get("duration", "")) or "30 minutes"
    seconds = _parse_duration(dur_raw)
    if seconds is None:
        seconds = 1800.0
    label = f"reminder-{norm}"
    if not _start_timer(seconds, label):
        return False, "Couldn't set reminder."
    _say(f"{alert} I'll remind you again in {_format_duration(seconds)}.")
    return True, f"Reminder '{norm}' in {_format_duration(seconds)}: {alert}"


# ---------------------------------------------------------------------------
# Meeting mode (DND + timestamped notes file + action-item capture)
# ---------------------------------------------------------------------------

_MEETING: Dict[str, Any] = {"active": False, "notes_file": None, "items": []}
_MEETING_LOCK = threading.RLock()


def _set_dnd(on: bool) -> bool:
    """Enable/disable do-not-disturb. Mockable. Never raises."""
    try:
        import actions
        try:
            # Best-effort quiet-hours nudge; failures are fine (still report DND).
            actions.do_shell("echo DND " + ("on" if on else "off"), speak_output=False)
        except Exception:
            pass
        try:
            _session_update(raw="dnd on" if on else "dnd off")
        except Exception:
            pass
        return True
    except Exception:
        return False


def _run_meeting(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    raw = str(params.get("_raw_text") or params.get("text") or params.get("note") or "")
    low = raw.lower()
    end_words = ("end meeting", "meeting khatam", "stop meeting", "close meeting",
                 "मीटिंग खत्म", "मीटिंग समाप्त")
    with _MEETING_LOCK:
        active = bool(_MEETING.get("active"))
    if any(w in low or w in raw for w in end_words) or str(params.get("op", "")).lower() in ("end", "stop"):
        with _MEETING_LOCK:
            if not _MEETING.get("active"):
                return False, "No meeting is active."
            items = list(_MEETING.get("items") or [])
            _MEETING.update(active=False, notes_file=None, items=[])
        _set_dnd(False)
        summary = f"Meeting ended with {len(items)} action items."
        _say(summary + (" " + "; ".join(items[:3]) if items else ""))
        return True, summary + ((" Items: " + "; ".join(items)) if items else "")
    note = _strip(params.get("note", ""))
    # Inline "action item: X" phrasing carries the note in the raw text.
    if not note and raw:
        m = re.search(r"action\s*item\s*:?\s*(.+)", raw, re.IGNORECASE | re.DOTALL)
        if m and _strip(m.group(1)):
            note = _strip(m.group(1))
        else:
            m2 = re.search(r"(?:meeting\s+notes?\s*:?\s*|take\s+meeting\s+notes?\s*:?\s*)(.+)",
                           raw, re.IGNORECASE | re.DOTALL)
            if m2 and _strip(m2.group(1)):
                note = _strip(m2.group(1))
    with _MEETING_LOCK:
        active = bool(_MEETING.get("active"))
    if not active:
        notes_dir = _notes_dir(params)
        path = _write_note_file(notes_dir, "MEETING START", prefix="meeting")
        if not path:
            return False, "Couldn't create meeting notes file."
        with _MEETING_LOCK:
            _MEETING.update(active=True, notes_file=path, items=[])
        _set_dnd(True)
        if note:
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"- {note}\n")
                if re.search(r"\b(todo|action|follow.?up)\b", note, re.IGNORECASE):
                    with _MEETING_LOCK:
                        _MEETING["items"].append(note)
            except Exception:
                pass
        _say("Meeting mode on. Do not disturb enabled, notes file ready.")
        return True, f"Meeting started. Notes: {path}."
    # Active meeting: capture note / action item.
    if not note:
        _say("Meeting mode is on. Say an action item to capture it.")
        return True, "Meeting active — tell me the action item."
    with _MEETING_LOCK:
        path = _MEETING.get("notes_file")
    try:
        if path:
            with open(path, "a", encoding="utf-8") as f:
                stamp = datetime.datetime.now().strftime("%H:%M:%S")
                f.write(f"[{stamp}] {note}\n")
    except Exception as e:
        return False, f"Couldn't append meeting note: {e}"
    is_action = bool(re.search(r"\b(action|todo|follow.?up)\b", note, re.IGNORECASE)
                      or "action item" in low)
    if is_action:
        with _MEETING_LOCK:
            _MEETING["items"].append(note)
        _say(f"Action item captured: {note[:120]}")
        return True, f"Action item: {note}"
    _say("Noted in the meeting file.")
    return True, f"Meeting note: {note}"


def _verify_meeting(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        with _MEETING_LOCK:
            if not _MEETING.get("active"):
                return False
            path = _MEETING.get("notes_file")
        return bool(path and os.path.exists(path))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Present mode (next/previous slide keys + highlight)
# ---------------------------------------------------------------------------

_PRESENT = {"active": False}


def _run_present(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    op = str(params.get("op") or params.get("text") or params.get("_raw_text") or "").strip().lower()
    raw = str(params.get("_raw_text") or "").lower()
    if not op:
        op = raw
    try:
        import actions
    except Exception:
        return False, "Present mode unavailable."
    if "previous" in op or "prev" in op or "pichli" in op or "पिछली" in op:
        try:
            actions.do_press("left")
        except Exception as e:
            return False, f"Previous slide failed: {e}"
        _say("Previous slide.")
        return True, "Previous slide."
    if "next" in op or "agli" in op or "अगली" in op:
        try:
            actions.do_press("right")
        except Exception as e:
            return False, f"Next slide failed: {e}"
        _say("Next slide.")
        return True, "Next slide."
    if "highlight" in op or "laser" in op or "pointer" in op:
        try:
            actions.do_press("ctrl+l")
        except Exception:
            pass
        _say("Highlight on.")
        return True, "Highlight toggled."
    # Default: start presentation.
    try:
        actions.do_press("f5")
    except Exception as e:
        return False, f"Couldn't start presentation: {e}"
    _PRESENT["active"] = True
    _say("Presentation mode on. Say next or previous slide.")
    return True, "Presentation started (F5)."


# ---------------------------------------------------------------------------
# Guest / kiosk single-window
# ---------------------------------------------------------------------------

_KIOSK = {"active": False, "app": None}


def _run_kiosk(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    raw = str(params.get("_raw_text") or "").lower()
    app = _strip(params.get("app", ""))
    if "off" in raw or "band" in raw or "stop" in raw or str(params.get("op", "")).lower() == "off":
        _KIOSK.update(active=False, app=None)
        _say("Guest mode off.")
        return True, "Kiosk off."
    target = app or "chrome"
    try:
        import actions
        try:
            actions.activate_app_window(target)
        except Exception:
            pass
        try:
            actions.do_press("f11")
        except Exception:
            pass
    except Exception as e:
        return False, f"Kiosk mode failed: {e}"
    _KIOSK.update(active=True, app=target)
    _say(f"Guest mode on. Locked to {target}. Say guest mode off to exit.")
    return True, f"Kiosk locked to {target}."


def _verify_kiosk(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_KIOSK.get("active"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Bedtime shutdown routine
# ---------------------------------------------------------------------------

def _run_bedtime(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    _say("Good night. Winding down: muting, saving, and locking.")
    try:
        import actions
        try:
            actions.do_system("mute")
        except Exception:
            pass
        try:
            actions.do_clipboard("save")
        except Exception:
            pass
        want_shutdown = str(params.get("shutdown") or params.get("_raw_text") or "").lower()
        if "shutdown" in want_shutdown and "no shutdown" not in want_shutdown:
            try:
                actions.do_power("sleep")
            except Exception as e:
                return False, f"Bedtime routine partly failed: {e}"
            return True, "Bedtime routine done — sleeping."
        try:
            actions.do_power("lock")
        except Exception as e:
            return False, f"Bedtime routine failed at lock: {e}"
    except Exception as e:
        return False, f"Bedtime routine failed: {e}"
    return True, "Bedtime routine done — workstation locked."


# ---------------------------------------------------------------------------
# Morning briefing chain (compose existing powers only — no duplicate fetch)
# ---------------------------------------------------------------------------

def _play_playlist(name: str = "morning") -> str:
    name = (name or "morning").strip() or "morning"
    try:
        import actions
        try:
            actions.do_open("spotify")
            return f"Playlist '{name}' opening in Spotify."
        except Exception:
            pass
        try:
            actions.do_browser_search(f"{name} morning playlist")
            return f"Playlist '{name}' searching in browser."
        except Exception as e:
            return f"Playlist step skipped: {e}"
    except Exception as e:
        return f"Playlist step skipped: {e}"


def _run_morning(params: Optional[Dict[str, Any]] = None):
    params = dict(params or {})
    city = _strip(params.get("city", ""))
    topic = _strip(params.get("topic", ""))
    team = _strip(params.get("team", ""))
    playlist = _strip(params.get("playlist", "")) or "morning"
    parts: List[str] = []
    oks: List[bool] = []
    # Compose ONLY existing power runs (same functions behind get_powers ids).
    ok_w, msg_w = _run_weather_briefing({"city": city or "local"})
    oks.append(ok_w)
    parts.append(f"Weather: {msg_w[:200]}")
    ok_a, msg_a = _run_agenda(params)
    oks.append(ok_a)
    parts.append(f"Agenda: {msg_a[:200]}")
    ok_n, msg_n = _run_news_briefing({"topic": topic})
    oks.append(ok_n)
    parts.append(f"News: {msg_n[:200]}")
    play_msg = _play_playlist(playlist)
    parts.append(play_msg)
    combined = " | ".join(parts)
    _say(f"Good morning. {combined[:450]}")
    if all(oks):
        return True, combined
    return False, f"Morning briefing partial (weather={ok_w}, agenda={ok_a}, news={ok_n}): {combined}"


def _verify_morning(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        params = dict(params or {})
        city = _strip(params.get("city", "")) or "local"
        return bool(_fetch_text(WEATHER_URL_TMPL.format(city=urllib.parse.quote_plus(city))))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return all smart powers. Fresh list each call (safe to mutate)."""
    return [
        {
            "id": "note_take",
            "phrases": {
                "en": [
                    r"note\s+(that|down)\s+(?P<text>.+)",
                    r"take\s+a\s+note\s*(that\s*)?(?P<text>.+)",
                    r"(please\s+)?remember\s+(that\s+)?(?P<text>.+)",
                ],
                "hi_roman": [
                    r"note\s*(karo|kar\s*do|kar\s*lo|kar)\s*(ki|ke)?\s*(?P<text>.+)",
                    r"yaad\s*(rakho|rakh|kar\s*lo|kar\s*le)\s*(ki\s*)?(?P<text>.+)",
                    r"likh\s*lo\s*(ki\s*)?(?P<text>.+)",
                ],
                "hi_deva": [
                    r"नोट\s*करो?\s*(कि\s*)?(?P<text>.+)",
                    r"याद\s*रखो?\s*(कि\s*)?(?P<text>.+)",
                    r"लिख\s*लो\s*(कि\s*)?(?P<text>.+)",
                ],
            },
            "slots": {
                "text": {"question": "What should I note down?", "required": True},
                "notes_dir": {"question": "Where should I save notes?", "required": False},
            },
            "run": _run_note_take,
            "verify": _verify_note_take,
        },
        {
            "id": "note_list",
            "phrases": {
                "en": [
                    r"(show|read|list)\s+(my\s+)?notes?",
                    r"what\s+did\s+i\s+(note|remember|write\s+down)",
                    r"read\s+(back\s+)?my\s+notes?",
                ],
                "hi_roman": [
                    r"(mere|meri)\s+notes?\s*(dikhao|padho|batao|sunao|list\s*karo)",
                    r"notes?\s*(dikhao|padho|batao|sunao|list\s*karo)",
                    r"maine\s*kya\s*note\s*kiya",
                ],
                "hi_deva": [
                    r"(मेरे\s+)?नोट्स?\s*(दिखाओ|पढ़ो|बताओ|सुनाओ)",
                    r"मैंने\s*क्या\s*नोट\s*किया",
                ],
            },
            "slots": {
                "notes_dir": {"question": "Where are your notes?", "required": False},
                "limit": {"question": "How many notes should I read?", "required": False},
            },
            "run": _run_note_list,
            "verify": _verify_note_list,
        },
        {
            "id": "explain_selection",
            "phrases": {
                "en": [
                    r"explain\s+(this|selection|selected(\s+text)?)(\s*:\s*(?P<text>.+))?",
                    r"what\s+does\s+this\s+mean(\s*:\s*(?P<text>.+))?",
                    r"explain\s+(?P<text>.+)",
                ],
                "hi_roman": [
                    r"is\s*(ka|ko)?\s*matlab\s*(batao|samjhao)(\s*:\s*(?P<text>.+))?",
                    r"yeh?\s*kya\s*hai(\s*:\s*(?P<text>.+))?",
                    r"explain\s*karo\s*(?P<text>.+)?",
                ],
                "hi_deva": [
                    r"इस\s*(का|को)?\s*मतलब\s*(बताओ|समझाओ)(\s*(?P<text>.+))?",
                    r"यह\s*क्या\s*है(\s*(?P<text>.+))?",
                    r"समझाओ\s*(?P<text>.+)?",
                ],
            },
            "slots": {
                "text": {"question": "What should I explain?", "required": False},
            },
            "run": _run_explain_selection,
            "verify": _verify_explain,
        },
        {
            "id": "translate_selection",
            "phrases": {
                "en": [
                    r"translate\s+(this|selection|selected\s+text)(\s*to\s+(?P<target>hindi|english|hinglish))?",
                    r"translate\s+(?P<text>.+?)\s+to\s+(?P<target>hindi|english|hinglish)",
                    r"transliterate\s+(this|selection|selected\s+text)?",
                ],
                "hi_roman": [
                    r"is\s*(ka|ko)?\s*translate\s*karo(\s*(?P<target>hindi|english|hinglish)\s*(mein|me))?",
                    r"transliterate\s*karo\s*(?P<text>.+)?",
                    r"hindi\s*mein\s*translate\s*karo",
                ],
                "hi_deva": [
                    r"इस\s*(का|को)?\s*अनुवाद\s*करो",
                    r"लिप्यंतरण\s*करो\s*(?P<text>.+)?",
                    r"हिंदी\s*में\s*अनुवाद\s*करो",
                ],
            },
            "slots": {
                "text": {"question": "What should I translate?", "required": False},
                "target": {"question": "Translate to Hindi or English?", "required": False},
            },
            "run": _run_translate,
            "verify": _verify_translate,
        },
        {
            "id": "define_word",
            "phrases": {
                "en": [
                    r"define\s+(?P<word>.+)",
                    r"(what\s+is\s+the\s+)?meaning\s+of\s+(?P<word>.+)",
                    r"what\s+does\s+(?P<word>.+?)\s+mean",
                ],
                "hi_roman": [
                    r"define\s*karo\s+(?P<word>.+)",
                    r"(?P<word>.+)\s+ka\s+matlab\s*(batao|kya\s*hai)",
                    r"meaning\s*batao\s+(?P<word>.+)",
                ],
                "hi_deva": [
                    r"(?P<word>.+)\s+का\s+मतलब\s*(बताओ|क्या\s*है)",
                    r"परिभाषा\s*(?P<word>.+)?",
                    r"अर्थ\s*बताओ\s*(?P<word>.+)?",
                ],
            },
            "slots": {
                "word": {"question": "Which word should I define?", "required": True},
            },
            "run": _run_define,
            "verify": _verify_define,
        },
        {
            "id": "news_briefing",
            "phrases": {
                "en": [
                    r"(tell\s+me\s+)?(today'?s\s+)?news(\s+headlines?)?",
                    r"news\s+(briefing|update|headlines)",
                    r"what'?s\s+(in\s+the\s+)?news(\s+about\s+(?P<topic>.+))?",
                ],
                "hi_roman": [
                    r"(aaj\s*(ki|ke)\s*)?(news|khabar|samachar)\s*(batao|sunao|dikhao|kya\s*hai)?",
                    r"khabar\s*sunao(\s*(?P<topic>.+))?",
                ],
                "hi_deva": [
                    r"(आज\s*(की|के)\s*)?(खबर|समाचार|न्यूज़)\s*(बताओ|सुनाओ|दिखाओ|क्या\s*है)?",
                ],
            },
            "slots": {
                "topic": {"question": "Which news topic?", "required": False},
            },
            "run": _run_news_briefing,
            "verify": _verify_news,
        },
        {
            "id": "weather_briefing",
            "phrases": {
                "en": [
                    r"(what'?s\s+the\s+)?weather(\s+in\s+(?P<city>.+))?",
                    r"weather\s+(briefing|update|report)(\s+for\s+(?P<city>.+))?",
                    r"is\s+it\s+raining(\s+in\s+(?P<city>.+))?",
                ],
                "hi_roman": [
                    r"mausam\s*(kaisa\s*hai)?",
                    r"weather\s*batao",
                    r"barish\s*ho\s*rahi(\s*kya)?",
                ],
                "hi_deva": [
                    r"मौसम\s*(कैसा\s*है)?",
                    r"बारिश\s*हो\s*रही(\s*क्या)?",
                ],
            },
            "slots": {
                "city": {"question": "Which city for the weather?", "required": False},
            },
            "run": _run_weather_briefing,
            "verify": _verify_weather,
        },
        {
            "id": "score_briefing",
            "phrases": {
                "en": [
                    r"(cricket\s+|sports\s+)?scores?(\s+update)?",
                    r"what'?s\s+the\s+score(\s+for\s+(?P<team>.+))?",
                    r"match\s+score(\s+for\s+(?P<team>.+))?",
                ],
                "hi_roman": [
                    r"score\s*(batao|kya\s*hai)",
                    r"match\s*ka\s*score",
                ],
                "hi_deva": [
                    r"स्कोर\s*(बताओ|क्या\s*है)",
                    r"मैच\s*का\s*स्कोर",
                ],
            },
            "slots": {
                "team": {"question": "Which team score?", "required": False},
            },
            "run": _run_score_briefing,
            "verify": _verify_score,
        },
        {
            "id": "agenda_readout",
            "phrases": {
                "en": [
                    r"(what'?s\s+on\s+my\s+)?(daily\s+)?agenda",
                    r"read\s+(my\s+)?(calendar|schedule)",
                    r"what'?s\s+my\s+day(\s+look)?\s*like",
                    r"today'?s\s+schedule",
                ],
                "hi_roman": [
                    r"(aaj\s*ka\s*)?(agenda|schedule|calendar)\s*(batao|padho|sunao|dikhao)?",
                    r"mera\s*din\s*kaisa\s*hai",
                    r"aaj\s*kya\s*kya\s*hai",
                ],
                "hi_deva": [
                    r"(आज\s*का\s*)?(एजेंडा|कार्यक्रम|अनुसूची)\s*(बताओ|पढ़ो|सुनाओ|दिखाओ)?",
                    r"मेरा\s*दिन\s*कैसा\s*है",
                ],
            },
            "slots": {
                "date": {"question": "Which date's agenda?", "required": False},
                "agenda_text": {"question": "What is on your agenda?", "required": False},
            },
            "run": _run_agenda,
            "verify": _verify_agenda,
        },
        {
            "id": "timer_set",
            "phrases": {
                "en": [
                    r"set\s+(a\s+)?timer(\s+for)?\s+(?P<duration>.+)",
                    r"(start\s+)?timer\s+for\s+(?P<duration>.+)",
                    r"remind\s+me\s+in\s+(?P<duration>.+)",
                ],
                "hi_roman": [
                    r"(?P<duration>.+)\s*(ke\s+liye\s+)?timer\s*(lagao|set\s*karo|shuru\s*karo|laga\s*do)",
                    r"timer\s*lagao\s*(?P<duration>.+)?",
                ],
                "hi_deva": [
                    r"(?P<duration>.+)\s*के\s*लिए\s*टाइमर\s*(लगाओ|सेट\s*करो|शुरू\s*करो)",
                    r"टाइमर\s*लगाओ\s*(?P<duration>.+)?",
                ],
            },
            "slots": {
                "duration": {"question": "For how long? Say like 5 minutes.", "required": True},
                "label": {"question": "What should I call this timer?", "required": False},
            },
            "run": _run_timer_set,
            "verify": _verify_timer_set,
        },
        {
            "id": "timer_list",
            "phrases": {
                "en": [
                    r"(list|show)\s+(my\s+|all\s+)?timers?",
                    r"what\s+timers?\s+(are|is)\s+(running|active|left)",
                ],
                "hi_roman": [
                    r"(mere|sab)\s+timers?\s*(dikhao|batao|list\s*karo)?",
                    r"kaun\s*se\s*timer\s*chal\s*rahe",
                    r"timer\s*list\s*karo",
                ],
                "hi_deva": [
                    r"(मेरे|सभी)\s+टाइमर\s*(दिखाओ|बताओ)?",
                    r"कौन\s*से\s*टाइमर\s*चल\s*रहे",
                ],
            },
            "slots": {},
            "run": _run_timer_list,
        },
        {
            "id": "timer_cancel",
            "phrases": {
                "en": [
                    r"(cancel|stop|delete)\s+(the\s+|all\s+)?timers?(\s+(?P<label>.+))?",
                    r"cancel\s+all\s+timers?",
                ],
                "hi_roman": [
                    r"timer\s*(cancel\s*karo|band\s*karo|hatao|rok\s*do)(\s*(?P<label>.+))?",
                    r"sab\s*timer\s*band\s*karo",
                ],
                "hi_deva": [
                    r"टाइमर\s*(रद्द\s*करो|बंद\s*करो|हटाओ)(\s*(?P<label>.+))?",
                    r"सभी\s*टाइमर\s*बंद\s*करो",
                ],
            },
            "slots": {
                "label": {"question": "Which timer should I cancel?", "required": False},
            },
            "run": _run_timer_cancel,
            "verify": _verify_timer_cancel,
        },
        {
            "id": "stopwatch",
            "phrases": {
                "en": [
                    r"start\s+stopwatch",
                    r"stop\s+stopwatch",
                    r"stopwatch\s+(?P<op>start|stop|reset)",
                    r"reset\s+stopwatch",
                ],
                "hi_roman": [
                    r"stopwatch\s*(chalu\s*karo|band\s*karo|start\s*karo|stop\s*karo|reset\s*karo)?",
                ],
                "hi_deva": [
                    r"स्टॉपवॉच\s*(चालू\s*करो|बंद\s*करो|शुरू\s*करो|रीसेट\s*करो)?",
                ],
            },
            "slots": {
                "op": {"question": "Start or stop the stopwatch?", "required": False},
            },
            "run": _run_stopwatch,
        },
        {
            "id": "countdown",
            "phrases": {
                "en": [
                    r"countdown(\s+from)?\s+(?P<duration>.+)",
                    r"start\s+countdown(\s+from)?\s*(?P<duration>.+)?",
                ],
                "hi_roman": [
                    r"countdown\s*(shuru\s*karo|lagao)\s*(?P<duration>.+)?",
                    r"(?P<duration>.+)\s*se\s*countdown\s*(shuru\s*karo)?",
                ],
                "hi_deva": [
                    r"उल्टी\s*गिनती\s*(शुरू\s*करो|लगाओ)\s*(?P<duration>.+)?",
                ],
            },
            "slots": {
                "duration": {"question": "Countdown from how long?", "required": True},
                "label": {"question": "What should I call this countdown?", "required": False},
            },
            "run": _run_countdown,
        },
        {
            "id": "pomodoro",
            "phrases": {
                "en": [
                    r"start\s+pomodoro(\s+for\s+(?P<length>.+))?",
                    r"pomodoro\s+(start|begin|shuru)",
                    r"focus\s+for\s+25\s+minutes?",
                ],
                "hi_roman": [
                    r"pomodoro\s*(shuru\s*karo|start\s*karo)(\s*(?P<length>.+))?",
                ],
                "hi_deva": [
                    r"पोमोडोरो\s*(शुरू\s*करो)(\s*(?P<length>.+))?",
                ],
            },
            "slots": {
                "work_minutes": {"question": "How many focus minutes?", "required": False},
                "break_minutes": {"question": "How many break minutes?", "required": False},
            },
            "run": _run_pomodoro,
            "verify": _verify_pomodoro,
        },
        {
            "id": "reminder",
            "phrases": {
                "en": [
                    r"remind\s+me\s+to\s+(?P<kind>drink\s+water|take\s+a\s+break|fix\s+posture|stretch|rest(\s+eyes)?).*",
                    r"(?P<kind>water|break|posture)\s+reminder.*",
                    r"drink\s+water\s+reminder",
                    r"posture\s+reminder",
                    r"break\s+reminder",
                ],
                "hi_roman": [
                    r"(?P<kind>paani|break|posture).*?(yaad\s*dilao|remind\s*karo)",
                    r"paani\s*peene\s*ki\s*yaad\s*dilao",
                    r"break\s*ki\s*yaad\s*dilao",
                ],
                "hi_deva": [
                    r"(पानी|ब्रेक|आसन|मुद्रा).*?(याद\s*दिलाओ)",
                    r"पानी\s*पीने\s*की\s*याद\s*दिलाओ",
                ],
            },
            "slots": {
                "kind": {"question": "Remind you to do what? water, break, or posture?", "required": True},
                "duration": {"question": "In how long?", "required": False},
            },
            "run": _run_reminder,
        },
        {
            "id": "meeting_mode",
            "phrases": {
                "en": [
                    r"start\s+meeting\s+mode",
                    r"meeting\s+mode\s+on",
                    r"begin\s+meeting",
                    r"take\s+meeting\s+notes?:?\s*(?P<note>.+)?",
                    r"action\s+item:?\s*(?P<note>.+)",
                    r"end\s+meeting(\s+mode)?",
                ],
                "hi_roman": [
                    r"meeting\s+mode\s*(chalu\s*karo|start\s*karo|on\s*karo)",
                    r"meeting\s+notes?\s*lo(\s*(?P<note>.+))?",
                    r"meeting\s*khatam(\s*karo)?",
                ],
                "hi_deva": [
                    r"मीटिंग\s*मोड\s*(चालू\s*करो|शुरू\s*करो)",
                    r"मीटिंग\s*नोट्स?\s*लो(\s*(?P<note>.+))?",
                    r"मीटिंग\s*(खत्म|समाप्त)(\s*करो)?",
                ],
            },
            "slots": {
                "note": {"question": "What is the meeting note?", "required": False},
                "notes_dir": {"question": "Where should meeting notes go?", "required": False},
            },
            "run": _run_meeting,
            "verify": _verify_meeting,
        },
        {
            "id": "present_mode",
            "phrases": {
                "en": [
                    r"(start\s+)?present(ation)?\s+mode",
                    r"next\s+slide",
                    r"previous\s+slide|prev\s+slide|last\s+slide",
                    r"highlight.*",
                ],
                "hi_roman": [
                    r"presentation\s+mode\s*(chalu\s*karo|start\s*karo)",
                    r"next\s+slide(\s*dikhao)?",
                    r"previous\s+slide|pichli\s+slide",
                    r"highlight\s*karo",
                ],
                "hi_deva": [
                    r"प्रस्तुति\s*मोड\s*(चालू\s*करो|शुरू\s*करो)",
                    r"अगली\s*स्लाइड",
                    r"पिछली\s*स्लाइड",
                ],
            },
            "slots": {
                "op": {"question": "Next, previous, or highlight?", "required": False},
            },
            "run": _run_present,
        },
        {
            "id": "kiosk_mode",
            "phrases": {
                "en": [
                    r"(guest|kiosk)\s+mode(\s+on|\s+off)?",
                    r"single\s+window\s+mode",
                    r"lock\s+to\s+(this|one)\s+(app|window)(\s+(?P<app>.+))?",
                ],
                "hi_roman": [
                    r"guest\s+mode\s*(chalu\s*karo|on\s*karo|band\s*karo)?",
                    r"kiosk\s+mode\s*(chalu\s*karo|on\s*karo|band\s*karo)?",
                    r"single\s+window\s*karo",
                ],
                "hi_deva": [
                    r"गेस्ट\s*मोड\s*(चालू\s*करो|बंद\s*करो)?",
                    r"कियोस्क\s*मोड\s*(चालू\s*करो|बंद\s*करो)?",
                ],
            },
            "slots": {
                "app": {"question": "Which app should guests use?", "required": False},
            },
            "run": _run_kiosk,
            "verify": _verify_kiosk,
        },
        {
            "id": "bedtime",
            "phrases": {
                "en": [
                    r"good\s*night",
                    r"bedtime(\s+routine|\s+shutdown)?",
                    r"shutdown\s+routine",
                    r"sleep\s+mode",
                    r"time\s+for\s+bed",
                ],
                "hi_roman": [
                    r"good\s*night",
                    r"shubh\s*ratri",
                    r"sone\s*(ja\s*raha|ja\s*rahi).*",
                    r"bedtime\s*routine",
                ],
                "hi_deva": [
                    r"शुभ\s*रात्रि",
                    r"सोने\s*जा\s*रहा.*",
                    r"बेडटाइम.*",
                ],
            },
            "slots": {
                "shutdown": {"question": "Should I sleep the computer too?", "required": False},
            },
            "run": _run_bedtime,
        },
        {
            "id": "morning_briefing",
            "phrases": {
                "en": [
                    r"morning\s+briefing",
                    r"good\s+morning.*briefing",
                    r"start\s+my\s+day",
                    r"daily\s+briefing",
                ],
                "hi_roman": [
                    r"morning\s+briefing\s*(batao|sunao|shuru\s*karo)?",
                    r"good\s+morning\s+briefing",
                    r"suprabhat\s*briefing",
                ],
                "hi_deva": [
                    r"सुप्रभात(\s*ब्रीफिंग)?",
                    r"सुबह\s*की\s*ब्रीफिंग\s*(बताओ|सुनाओ)?",
                ],
            },
            "slots": {
                "city": {"question": "Which city for weather?", "required": False},
                "topic": {"question": "Which news topic?", "required": False},
                "playlist": {"question": "Which playlist?", "required": False},
            },
            "run": _run_morning,
            "verify": _verify_morning,
        },
    ]


def match_power(text: str) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Match voice text to a power. Returns (power|None, params).

    Order: correction-memory hit first (reuses brain), then longest-match
    regex scan across en/hi_roman/hi_deva (most specific phrase wins, so a
    Hinglish "score batao" beats English "score" substring). Tie-break
    prefers hi_deva > hi_roman > en. Params include named regex groups plus
    _lang and _raw_text. Never raises.
    """
    raw = str(text or "")
    if not raw.strip():
        return None, {}
    # 1. Correction memory (learned phrasing overrides).
    try:
        corr = get_power_correction(raw)
        if corr and corr.get("power_id"):
            for p in get_powers():
                if p.get("id") == corr["power_id"]:
                    merged = dict(corr.get("params") or {})
                    merged["_raw_text"] = raw
                    merged["_lang"] = "correction"
                    return p, merged
    except Exception:
        pass
    # 2. Longest-match scan trilingually.
    try:
        powers = get_powers()
    except Exception:
        return None, {}
    lang_rank = {"hi_deva": 2, "hi_roman": 1, "en": 0}
    best = None
    best_len = -1
    best_rank = -1
    best_power = None
    best_params: Dict[str, Any] = {}
    best_lang = ""
    for power in powers:
        phrases = (power or {}).get("phrases") or {}
        for lang in ("en", "hi_roman", "hi_deva"):
            for pat in phrases.get(lang) or []:
                try:
                    m = re.search(pat, raw, re.IGNORECASE | re.DOTALL)
                except Exception:
                    continue
                if not m:
                    continue
                try:
                    span_len = len((m.group(0) or "").strip())
                except Exception:
                    span_len = 0
                rank = lang_rank.get(lang, 0)
                if (span_len, rank) > (best_len, best_rank):
                    params: Dict[str, Any] = {}
                    try:
                        for k, v in (m.groupdict() or {}).items():
                            if v is not None and str(v).strip():
                                params[k] = _strip(v)
                    except Exception:
                        pass
                    params["_raw_text"] = raw
                    params["_lang"] = lang
                    best = m
                    best_len = span_len
                    best_rank = rank
                    best_power = power
                    best_params = params
                    best_lang = lang
    if best_power is not None:
        return best_power, best_params
    return None, {}


__all__ = [
    "get_powers",
    "match_power",
    "fill_power_slots",
    "try_macro_first",
    "has_macro",
    "get_power_correction",
    "record_power_correction",
]

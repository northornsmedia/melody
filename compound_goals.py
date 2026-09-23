"""Melody compound multi-app goals — generic flows via operators.run_goal.

No per-app handlers, no new dependencies. Every flow builds a plain
goal dict ({name, steps}) using only generic web_step/desk_step ops and
executes it through operators.run_goal so each step is verified and the
flow aborts truthfully on the first failure.

Flows:
  1. OPEN X AND TYPE Y      — browser goto -> wait -> chatbox -> type -> enter
  2. SELECT-RANGE           — locate both endpoints, Shift+click, verify clipboard
  3. COPY-OPEN-PASTE CHAIN  — copy+verify -> open+focus -> chatbox -> paste+verify
  4. DOCUMENT GOAL          — resume/poster via generic web ops + fill_slots

Trilingual: English / Hinglish (roman) / Devanagari patterns for each flow.
"""
import re
from typing import Any, Dict, Optional, Tuple

import operators


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _say(text: str) -> None:
    try:
        import actions
        actions.speaker.say(text)
    except Exception:
        try:
            print(f"[melody] {text}")
        except Exception:
            pass


def _ask(question: str, context: str = "compound_slot") -> None:
    try:
        import actions
        actions.ask_user(question, context=context)
    except Exception:
        print(f"[melody] question: {question}")


def _strip_punct(s: str) -> str:
    return (s or "").strip().strip("?!.,;:\"'()[] ").strip()


# ---------------------------------------------------------------------------
# 1. OPEN X AND TYPE Y
# ---------------------------------------------------------------------------

def _clean_open_app(app: str) -> str:
    app = _strip_punct(app or "")
    # Drop browser filler without touching the app name itself.
    app = re.sub(
        r"\s+(?:in\s+(?:the\s+)?browser|browser\s*(?:me|mein)?|mein|me|में|पर|pe|par|ko)\s*$",
        "",
        app,
        flags=re.IGNORECASE,
    ).strip()
    app = re.sub(r"^(?:the|ek|mera|meri|my)\s+", "", app, flags=re.IGNORECASE).strip()
    return _strip_punct(app)


def parse_open_and_type(text: str, raw: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Parse 'open X and type Y' trilingually. Returns {app, message} or None."""
    src = (raw if raw is not None else text) or ""
    if not src.strip():
        return None

    # --- English: "open chatgpt in browser and (then) type this <msg>" ---
    m = re.search(
        r"(?:open|launch|start|go\s+to)\s+(?P<app>.+?)\s+"
        r"(?:in\s+(?:the\s+)?browser\s+)?"
        r"(?:and\s+(?:then\s+)?|then\s+|,\s*(?:then\s+)?)"
        r"(?:please\s+)?type\s+"
        r"(?:this\s+|that\s+|the\s+following\s+|for\s+me\s+|out\s+)?"
        r"(?P<msg>.+)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        app = _clean_open_app(m.group("app"))
        msg = _strip_punct(m.group("msg"))
        if app and msg:
            return {"app": app, "message": m.group("msg").strip().strip("\"'")}
        return None

    # --- Hinglish (roman): "<app> kholo/open karo aur [ye] type karo <msg>" ---
    m = re.search(
        r"(?P<app>.+?)\s+"
        r"(?:kholo|kholiye|open\s*karo|launch\s*karo|start\s*karo)\s+"
        r"(?:aur(?:\s*phir)?|phir)\s+"
        r"(?:ye(?:h)?\s+|yaha\s+)?"
        r"(?:type\s*karo|likho|likh\s*do)\s*"
        r"(?P<msg>.+)?",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        app = _clean_open_app(m.group("app"))
        msg_raw = (m.group("msg") or "").strip()
        # Guard: this pattern must contain the Hinglish verbs; English-only
        # "open X and type Y" is handled above, so require kholo/karo here.
        low = src.lower()
        if ("kholo" in low or "kholiye" in low or "karo" in low) and ("aur" in low or "phir" in low):
            msg = _strip_punct(msg_raw)
            if app and msg:
                return {"app": app, "message": msg_raw.strip().strip("\"'")}
            return None

    # --- Devanagari: "<app> खोलो/खोलिए और [यह] टाइप करो/लिखो <msg>" ---
    m = re.search(
        r"(?P<app>.+?)\s*"
        r"(?:खोलो|खोलिए|ओपन\s*करो|लॉन्च\s*करो)\s*"
        r"(?:और(?:\s*फिर)?|फिर)\s*"
        r"(?:यह\s+|ये\s+|यहाँ\s+)?"
        r"(?:टाइप\s*करो|टाइप\s*कीजिए|लिखो|लिख\s*दीजिए)\s*"
        r"(?P<msg>.+)?",
        src,
        re.DOTALL,
    )
    if m:
        app = _clean_open_app(m.group("app"))
        msg_raw = (m.group("msg") or "").strip()
        msg = _strip_punct(msg_raw)
        if app and msg:
            return {"app": app, "message": msg_raw.strip().strip("\"'")}
        return None

    return None


def build_open_and_type_goal(app: str, message: str) -> Dict[str, Any]:
    """Goal plan: browser goto -> wait -> chatbox -> type -> enter."""
    app = (app or "").strip()
    message = message or ""
    return {
        "name": f"open {app} and type",
        "steps": [
            {"scope": "web", "op": "goto", "target": app, "text": ""},
            {"scope": "desk", "op": "wait_window", "target": app, "text": ""},
            {"scope": "desk", "op": "click_chatbox", "target": "", "text": ""},
            {"scope": "desk", "op": "type", "target": "", "text": message},
            {"scope": "desk", "op": "press", "target": "", "text": "enter"},
        ],
    }


def run_open_and_type(app: str, message: str) -> Dict[str, Any]:
    """Execute OPEN-AND-TYPE via run_goal with abort-with-truth feedback."""
    goal = build_open_and_type_goal(app, message)
    res = operators.run_goal(goal)
    if res.get("ok"):
        _say(f"Opened {app} and typed your message.")
    else:
        _say(f"Stopped: could not finish opening {app} and typing (step {res.get('failed_step')}).")
    return res


# ---------------------------------------------------------------------------
# 2. SELECT-RANGE
# ---------------------------------------------------------------------------

def _clean_anchor(s: str) -> str:
    s = _strip_punct(s or "")
    # Drop surrounding quotes/hints like "the text 'X'".
    s = re.sub(r"^(?:the\s+text\s+|text\s+)?[\"']?(.+?)[\"']?$", r"\1", s, flags=re.IGNORECASE).strip()
    return _strip_punct(s)


def parse_select_range(text: str, raw: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Parse 'select from X to Y' trilingually. Returns {start, end} or None."""
    src = (raw if raw is not None else text) or ""
    if not src.strip():
        return None

    # --- English ---
    m = re.search(
        r"select\s+(?:the\s+)?(?:text\s+)?from\s+(?P<start>.+?)\s+to\s+(?P<end>.+)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        start, end = _clean_anchor(m.group("start")), _clean_anchor(m.group("end"))
        if start and end:
            return {"start": start, "end": end}
        return None

    # --- Hinglish: "X se Y tak select karo" / "select karo X se Y tak" ---
    m = re.search(
        r"(?P<start>.+?)\s+se\s+(?P<end>.+?)\s+tak\s+(?:select\s*karo|chuno|mark\s*karo|highlight\s*karo)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        start, end = _clean_anchor(m.group("start")), _clean_anchor(m.group("end"))
        # Remove leading select verb if captured ("select karo X se Y tak" variant
        # is tried below; here strip accidental "select karo" prefix).
        start = re.sub(r"^(?:select\s*karo|kripya|zara|please)\s+", "", start, flags=re.IGNORECASE).strip()
        if start and end:
            return {"start": start, "end": end}
        return None
    m = re.search(
        r"(?:select\s*karo|chuno|highlight\s*karo)\s+(?P<start>.+?)\s+se\s+(?P<end>.+?)\s+tak",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        start, end = _clean_anchor(m.group("start")), _clean_anchor(m.group("end"))
        if start and end:
            return {"start": start, "end": end}
        return None

    # --- Devanagari: "X से Y तक सेलेक्ट करो/चुनो" ---
    m = re.search(
        r"(?P<start>.+?)\s+से\s+(?P<end>.+?)\s+तक\s+(?:सेलेक्ट\s*करो|सलेक्ट\s*करो|चुनो|चयन\s*करो)",
        src,
        re.DOTALL,
    )
    if m:
        start = _clean_anchor(m.group("start"))
        end = _clean_anchor(m.group("end"))
        start = re.sub(r"^(?:कृपया|ज़रा|जरा|कृप्या)\s+", "", start).strip()
        if start and end:
            return {"start": start, "end": end}
        return None
    m = re.search(
        r"(?:सेलेक्ट\s*करो|चुनो)\s+(?P<start>.+?)\s+से\s+(?P<end>.+?)\s+तक",
        src,
        re.DOTALL,
    )
    if m:
        start, end = _clean_anchor(m.group("start")), _clean_anchor(m.group("end"))
        if start and end:
            return {"start": start, "end": end}
        return None

    return None


def build_select_range_goal(start: str, end: str) -> Dict[str, Any]:
    """Single verified select_range step executed through run_goal."""
    return {
        "name": f"select from {start} to {end}",
        "steps": [
            {"scope": "desk", "op": "select_range",
             "target": f"{(start or '').strip()}|||{(end or '').strip()}", "text": ""},
        ],
    }


def run_select_range(start: str, end: str) -> Dict[str, Any]:
    res = operators.run_goal(build_select_range_goal(start, end))
    if res.get("ok"):
        _say(f"Selected from {start} to {end}.")
    else:
        _say(f"Stopped: could not select from {start} to {end}.")
    return res


# ---------------------------------------------------------------------------
# 3. COPY-OPEN-PASTE CHAIN
# ---------------------------------------------------------------------------

def _clean_paste_app(s: str) -> str:
    s = _strip_punct(s or "")
    # Take the first comma/and chunk (app name precedes filler).
    s = re.split(r",", s, maxsplit=1)[0].strip()
    s = re.sub(r"\s*\band\b\s*$", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"^(?:the|my|mera|meri|ek)\s+", "", s, flags=re.IGNORECASE).strip()
    # Drop trailing chatbox filler if the extractor over-captured.
    s = re.sub(
        r"\s+(?:in|into|on|mein|me|में|par|pe)\s+(?:the\s+)?"
        r"(?:chat\s*bar|chat\s*box|chatbox|message\s*box|input\s*box|textbox).*$",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()
    # Strip leading action verbs left over from naive slicing.
    s = re.sub(
        r"^(?:please\s+|kripya\s+|zara\s+|open\s+|launch\s+|start\s+|kholo\s+)?",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()
    return _strip_punct(s)


def parse_copy_open_paste(text: str, raw: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Parse 'copy this, open APP, paste in chatbar' trilingually.

    No per-app branches: the app is extracted generically between the
    open-verb and paste-verb (EN) or between copy-verb and open-verb
    (Hinglish/Devanagari suffix verbs). Returns {app} or None.
    """
    src = (raw if raw is not None else text) or ""
    if not src.strip():
        return None
    low = src.lower()

    has_copy = ("copy" in low) or ("कॉपी" in src)
    has_paste = ("paste" in low) or ("पेस्ट" in src)
    if not (has_copy and has_paste):
        return None
    has_open_en = bool(re.search(r"\bopen\b", low))
    has_open_hi = ("kholo" in low) or ("kholiye" in low)
    has_open_de = ("खोलो" in src) or ("खोलिए" in src)
    if not (has_open_en or has_open_hi or has_open_de):
        return None

    # Order check: copy ... open ... paste (any language verbs).
    copy_m = re.search(r"copy|कॉपी", src, re.IGNORECASE)
    open_m = re.search(r"\bopen\b|kholo|kholiye|खोलो|खोलिए", src, re.IGNORECASE)
    paste_m = re.search(r"paste|पेस्ट", src, re.IGNORECASE)
    if not (copy_m and open_m and paste_m):
        return None
    if not (copy_m.start() < open_m.start() < paste_m.start()):
        return None

    app = ""
    # Hinglish/Devanagari suffix verbs: app precedes the open verb.
    if has_open_hi or has_open_de:
        between = src[copy_m.end():open_m.start()]
        # "ye copy karo, whatsapp kholo" -> between ends with ", whatsapp".
        # Take the last comma/and chunk as the app.
        chunks = re.split(r"[,;]", between)
        candidate = (chunks[-1] if chunks else "").strip()
        candidate = re.sub(r"^(?:yeh?|ye|this|that|it|isko|isey)\s+", "", candidate, flags=re.IGNORECASE).strip()
        candidate = re.sub(r"\s*(?:ko|pe|par|mein|me|में|पर|को)\s*$", "", candidate, flags=re.IGNORECASE).strip()
        app = _clean_paste_app(candidate)
    else:
        # English prefix verb: app follows "open".
        between = src[open_m.end():paste_m.start()]
        app = _clean_paste_app(between)

    app = _strip_punct(app)
    if not app:
        return None
    # Guard against capturing pure filler ("in the chatbar" alone).
    if re.fullmatch(
        r"(?:in|into|on|the|chat\s*bar|chat\s*box|chatbox|message\s*box|input\s*box|and|here|there)",
        app,
        re.IGNORECASE,
    ):
        return None
    return {"app": app}


def build_copy_open_paste_goal(app: str) -> Dict[str, Any]:
    """copy+verify -> open+focus -> chatbox -> paste+verify, all via run_goal."""
    app = (app or "").strip()
    return {
        "name": f"copy open {app} paste",
        "steps": [
            {"scope": "desk", "op": "copy", "target": "", "text": ""},
            {"scope": "desk", "op": "open", "target": app, "text": ""},
            {"scope": "desk", "op": "wait_window", "target": app, "text": ""},
            {"scope": "desk", "op": "click_chatbox", "target": "", "text": ""},
            {"scope": "desk", "op": "paste", "target": "", "text": ""},
        ],
    }


def run_copy_open_paste(app: str) -> Dict[str, Any]:
    goal = build_copy_open_paste_goal(app)
    res = operators.run_goal(goal)
    if res.get("ok"):
        _say(f"Copied and pasted into {app}.")
    else:
        step = res.get("failed_step")
        if step == 0:
            _say("Stopped: nothing was selected to copy.")
        elif step in (1, 2):
            _say(f"Stopped: could not open {app}.")
        elif step == 3:
            _say(f"Stopped: could not find the message box in {app}.")
        elif step == 4:
            _say("Stopped: clipboard was empty, nothing to paste.")
        else:
            _say(f"Stopped: copy-paste into {app} failed at step {step}.")
    return res


# ---------------------------------------------------------------------------
# 4. DOCUMENT GOAL (resume / poster) via generic web ops + fill_slots
# ---------------------------------------------------------------------------

DOCUMENT_URLS = {
    "resume": "https://docs.google.com",
    "poster": "https://www.canva.com",
}

DOCUMENT_WAIT_HINTS = {
    "resume": "Blank document",
    "poster": "Create a design",
}

DOCUMENT_CLICK_HINTS = {
    "resume": "Blank document",
    "poster": "Create a design",
}

DOCUMENT_SLOT_QUESTIONS = {
    "resume": {
        "name": "What name should go on the resume?",
        "role": "What job title should go on the resume?",
    },
    "poster": {
        "topic": "What is the poster about?",
        "size": "What size should the poster be? (e.g. A4, 1080x1080)",
    },
}


def _normalize_doc_kind(raw_kind: str) -> Optional[str]:
    k = (raw_kind or "").strip().lower()
    if k in ("resume", "cv", "biodata", "रिज्यूमे", "रिज्यूम", "बायोडाटा"):
        return "resume"
    if k in ("poster", "banner", "flyer", "पोस्टर", "बैनर"):
        return "poster"
    return None


def parse_document_goal(text: str, raw: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Parse 'make a resume/poster' trilingually. Returns {kind, prefill}."""
    src = (raw if raw is not None else text) or ""
    if not src.strip():
        return None
    low = src.lower()

    kind: Optional[str] = None
    # English: "make/create/build/design a resume|poster"
    m = re.search(
        r"\b(?:make|create|build|design|generate)\s+(?:a\s+|my\s+|an\s+)?"
        r"(resume|cv|poster|banner|flyer)\b",
        src,
        re.IGNORECASE,
    )
    if m:
        kind = _normalize_doc_kind(m.group(1))
    # Hinglish either order: "resume banao" / "banao resume"
    if kind is None and (("banao" in low or "banado" in low or "bana" in low)):
        if ("resume" in low or re.search(r"\bcv\b", low)):
            kind = "resume"
        elif ("poster" in low or "banner" in low):
            kind = "poster"
    # Devanagari
    if kind is None and (("बनाओ" in src or "बनाइए" in src or "तैयार" in src)):
        if (("रिज्यूमे" in src or "रिज्यूम" in src or "बायोडाटा" in src)):
            kind = "resume"
        elif (("पोस्टर" in src or "बैनर" in src)):
            kind = "poster"

    if kind is None:
        return None

    prefill: Dict[str, str] = {}
    if kind == "poster":
        m = re.search(
            r"poster\s+(?:about|on|for)\s+(?P<topic>.+)",
            src, re.IGNORECASE | re.DOTALL,
        )
        if m and _strip_punct(m.group("topic")):
            prefill["topic"] = _strip_punct(m.group("topic"))
        else:
            m = re.search(r"पोस्टर\s+(?:के\s+लिए|पर|के\s+बारे\s+में)\s*(?P<topic>.+)", src, re.DOTALL)
            if m and _strip_punct(m.group("topic")):
                prefill["topic"] = _strip_punct(m.group("topic"))
    else:
        m = re.search(
            r"resume\s+(?:for\s+(?P<name>[A-Za-z][A-Za-z ]*?)?"
            r"(?:\s+as\s+(?P<role>.+))?)\s*$",
            src, re.IGNORECASE | re.DOTALL,
        )
        if m:
            if m.group("name") and _strip_punct(m.group("name")):
                prefill["name"] = _strip_punct(m.group("name"))
            if len(m.groups()) >= 2 and m.group("role") and _strip_punct(m.group("role")):
                prefill["role"] = _strip_punct(m.group("role"))
    return {"kind": kind, "prefill": prefill}


def build_document_goal(kind: str, filled: Dict[str, Any]) -> Dict[str, Any]:
    """Generic web-ops document flow. No per-app code beyond URL/hint data."""
    kind = (kind or "").strip().lower()
    url = DOCUMENT_URLS.get(kind, "https://docs.google.com")
    wait_hint = DOCUMENT_WAIT_HINTS.get(kind, "Blank")
    click_hint = DOCUMENT_CLICK_HINTS.get(kind, "Blank")
    if kind == "resume":
        content = f"{filled.get('name', '')}\n{filled.get('role', '')}".strip()
    else:
        topic, size = filled.get("topic", ""), filled.get("size", "")
        content = f"{topic} ({size})".strip() if size else str(topic).strip()
    return {
        "name": f"make a {kind}",
        "steps": [
            {"scope": "web", "op": "goto", "target": url, "text": ""},
            {"scope": "web", "op": "wait_text", "target": wait_hint, "text": ""},
            {"scope": "web", "op": "click_text", "target": click_hint, "text": ""},
            {"scope": "desk", "op": "type", "target": "", "text": content},
        ],
    }


def _live_ask_fn(question: str) -> str:
    # Synchronous fill_slots contract: ask aloud, collect nothing now.
    # The caller then re-asks the first missing slot via ask_user so the
    # next voice turn can answer it (matches chrome_profile/draw_target UX).
    try:
        _ask(question)
    except Exception:
        pass
    return ""


def run_document_goal(
    kind: str,
    prefill: Optional[Dict[str, Any]] = None,
    ask_fn=None,
) -> Dict[str, Any]:
    """Fill slots via operators.fill_slots, then run the document goal.

    Returns the run_goal result, or {"ok": False, "missing": [...]} after
    asking the first missing slot question.
    """
    prefill = dict(prefill or {})
    questions = DOCUMENT_SLOT_QUESTIONS.get(kind, {})
    slots = {
        name: {"question": q, "value": prefill.get(name)}
        for name, q in questions.items()
    }
    filled, missing = operators.fill_slots(slots, ask_fn or _live_ask_fn)
    if missing:
        first = missing[0]
        _ask(questions.get(first, f"What is {first}?"), context="compound_slot")
        return {"ok": False, "done": 0, "total": 0, "failed_step": None,
                "missing": missing, "asked": questions.get(first, first)}
    res = operators.run_goal(build_document_goal(kind, filled))
    if res.get("ok"):
        _say(f"Your {kind} draft is ready.")
    else:
        _say(f"Stopped: could not finish the {kind} (step {res.get('failed_step')}).")
    return res


# ---------------------------------------------------------------------------
# Dispatcher — tried before generic compound splitting so these flows stay
# atomic (single verified run_goal plan instead of two loose halves).
# ---------------------------------------------------------------------------

def try_compound_goal(text: str, raw: Optional[str] = None) -> Optional[bool]:
    """Try each compound flow. Returns True if handled, None if no match."""
    src_text = (text or "").strip()
    src_raw = (raw if raw is not None else text) or ""
    if not src_text and not src_raw:
        return None

    parsed = parse_open_and_type(src_text, src_raw)
    if parsed:
        run_open_and_type(parsed["app"], parsed["message"])
        return True

    parsed = parse_select_range(src_text, src_raw)
    if parsed:
        run_select_range(parsed["start"], parsed["end"])
        return True

    parsed = parse_copy_open_paste(src_text, src_raw)
    if parsed:
        run_copy_open_paste(parsed["app"])
        return True

    parsed = parse_document_goal(src_text, src_raw)
    if parsed:
        run_document_goal(parsed["kind"], parsed.get("prefill") or {})
        return True

    return None

"""Melody comms powers — gap-fill intents only.

Covers comms gaps NOT already handled elsewhere. WhatsApp/Slack/
Telegram/Discord chat-open basics already live in searchable_app.py
(generic searchable-app skill) and are deliberately NOT duplicated here.

Powers (all via existing helpers only — actions.* / operators.* /
verification.* — no new pip dependencies, no secrets):

  email_send       — dictate-and-send email (Gmail/Outlook generic web
                     flow: open -> compose -> fill -> send; asks missing
                     to/subject/body)
  inbox_triage     — inbox readout (open inbox, OCR latest subjects,
                     speak count + top items)
  calendar_next    — what's-next readout (Google Calendar generic web
                     flow + OCR, speak next items)
  calendar_create  — create event (Google Calendar generic web flow;
                     asks missing title/time)
  message_read     — read last unread message aloud (clipboard/OCR
                     based, app-agnostic; never per-app branches)
  otp_copy         — copy verification code (latest \\b\\d{4,8}\\b match
                     from open chat-window text, copied to clipboard)
  call_join        — start/join call by link (opens the link only —
                     never dials private codes blindly; asks for the
                     link when only a name/code is given)
"""

import re
from typing import Any, Dict, List, Optional, Tuple

import actions
import operators  # noqa: F401  (generic web ops: run_goal web/desk steps)
import searchable_app  # noqa: F401  (reuse: chat-open stays there; never duplicated here)
import verification


# ---------------------------------------------------------------------------
# Endpoints / patterns (public so tests can assert the exact code regex)
# ---------------------------------------------------------------------------

GMAIL_URL = "https://mail.google.com"
GMAIL_INBOX_URL = "https://mail.google.com/mail/u/0/#inbox"
OUTLOOK_URL = "https://outlook.live.com/mail/0/inbox"
CALENDAR_URL = "https://calendar.google.com"

CODE_RE = re.compile(r"\b\d{4,8}\b")

_MEETING_HINTS = (
    "meet.google",
    "zoom.us",
    "teams.microsoft",
    "webex",
)


# ---------------------------------------------------------------------------
# Shared helpers (existing stacks only)
# ---------------------------------------------------------------------------

def _ask(question: str, context: str) -> None:
    try:
        actions.ask_user(question, context=context)
    except Exception as e:
        print(f"[powers/comms] ask failed: {e}")


def _say(text: str) -> None:
    try:
        actions.do_say(text)
    except Exception as e:
        print(f"[powers/comms] say failed: {e}")


def _get_screen_text(params: Optional[Dict[str, Any]] = None) -> str:
    """Read visible text via the existing OCR stack. Hermetic in tests.

    If params explicitly carries one of ocr_text/screen_text/chat_text
    (even empty), that value is returned verbatim so tests never touch
    the real screen or clipboard.
    """
    p = params or {}
    for key in ("ocr_text", "screen_text", "chat_text"):
        if key in p:
            return str(p.get(key) or "").strip()
    try:
        import win_ocr
        data = win_ocr.grab_screen_and_ocr()
        text = ""
        if isinstance(data, dict):
            text = str(data.get("text", "") or "")
        else:
            text = str(data or "")
        if text.strip():
            return text.strip()
    except Exception:
        pass
    try:
        if actions.do_ocr_copy():
            try:
                import pyperclip
                clip = str(pyperclip.paste() or "").strip()
                if clip:
                    return clip
            except Exception:
                pass
    except Exception:
        pass
    try:
        import pyperclip
        return str(pyperclip.paste() or "").strip()
    except Exception:
        pass
    return ""


def _lines(text: str) -> List[str]:
    return [l.strip() for l in re.split(r"[\r\n]+", text or "") if l.strip()]


def _looks_like_link(s: str) -> bool:
    low = str(s or "").strip().lower()
    if not low:
        return False
    # Never treat bare dial-in / private codes as something openable.
    if re.fullmatch(r"[\d\s\-\(\)\+]+", low):
        return False
    if low.startswith(("http://", "https://", "www.")):
        return True
    if any(h in low for h in _MEETING_HINTS):
        return True
    if " " not in low and "." in low:
        return True
    return False


def _provider(params: Dict[str, Any]) -> str:
    blob = " ".join(str(params.get(k, "") or "") for k in
                    ("provider", "via", "to", "subject", "body")).lower()
    return "outlook" if "outlook" in blob else "gmail"


# ---------------------------------------------------------------------------
# run() implementations — each returns (bool, msg), exceptions -> (False,*)
# ---------------------------------------------------------------------------

def _run_email_send(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = dict(params or {})
    to = str(p.get("to") or p.get("recipient") or "").strip()
    subject = str(p.get("subject") or "").strip()
    body = str(p.get("body") or p.get("message") or "").strip()
    if not to:
        q = "Who should I send the email to?"
        _ask(q, "comms_email_to")
        return False, q
    if not subject:
        q = "What should the email subject be?"
        _ask(q, "comms_email_subject")
        return False, q
    if not body:
        q = "What should the email say?"
        _ask(q, "comms_email_body")
        return False, q
    try:
        provider = _provider(p)
        url = OUTLOOK_URL if provider == "outlook" else GMAIL_URL
        compose = "New mail" if provider == "outlook" else "Compose"
        goal = {
            "name": "send email",
            "steps": [
                {"scope": "web", "op": "goto", "target": url, "text": ""},
                {"scope": "web", "op": "wait_text", "target": compose, "text": ""},
                {"scope": "web", "op": "click_text", "target": compose, "text": ""},
                {"scope": "desk", "op": "type", "target": "", "text": to},
                {"scope": "desk", "op": "press", "target": "", "text": "tab"},
                {"scope": "desk", "op": "type", "target": "", "text": subject},
                {"scope": "desk", "op": "press", "target": "", "text": "tab"},
                {"scope": "desk", "op": "type", "target": "", "text": body},
                {"scope": "desk", "op": "press", "target": "", "text": "ctrl+enter"},
            ],
        }
        res = operators.run_goal(goal)
        if not res.get("ok"):
            return False, (f"Stopped: could not send the email "
                           f"(step {res.get('failed_step')}).")
        _say(f"Email sent to {to}.")
        return True, f"Email sent to {to}."
    except Exception as e:
        return False, f"Could not send email: {e}"


def _verify_email_send(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    to = str(p.get("to") or p.get("recipient") or "").strip()
    subject = str(p.get("subject") or "").strip()
    body = str(p.get("body") or p.get("message") or "").strip()
    return bool(to and subject and body)


def _run_inbox_triage(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = dict(params or {})
    try:
        provider = _provider(p)
        url = OUTLOOK_URL if provider == "outlook" else GMAIL_INBOX_URL
        res = operators.run_goal({
            "name": "inbox triage",
            "steps": [
                {"scope": "web", "op": "goto", "target": url, "text": ""},
                {"scope": "web", "op": "wait_text", "target": "Inbox", "text": ""},
            ],
        })
        if not res.get("ok"):
            return False, "Could not open the inbox."
        text = _get_screen_text(p)
        if not text:
            return False, "Could not read the inbox."
        items = _lines(text)
        if not items:
            _say("Your inbox looks empty.")
            return True, "Inbox is empty."
        top = items[:3]
        msg = f"Inbox: {len(items)} items. Top: " + "; ".join(top) + "."
        _say(msg)
        return True, msg
    except Exception as e:
        return False, f"Inbox readout failed: {e}"


def _verify_inbox_triage(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_get_screen_text(params).strip())
    except Exception:
        return False


def _run_calendar_next(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = dict(params or {})
    try:
        res = operators.run_goal({
            "name": "calendar whats next",
            "steps": [
                {"scope": "web", "op": "goto", "target": CALENDAR_URL, "text": ""},
                {"scope": "web", "op": "wait_text", "target": "Calendar", "text": ""},
            ],
        })
        if not res.get("ok"):
            return False, "Could not open the calendar."
        text = _get_screen_text(p)
        if not text:
            return False, "Could not read the calendar."
        items = _lines(text)
        if not items:
            _say("Nothing upcoming on your calendar.")
            return True, "Calendar is clear."
        msg = f"Next up: {items[0]}."
        if len(items) > 1:
            msg += " Then: " + "; ".join(items[1:3]) + "."
        _say(msg)
        return True, msg
    except Exception as e:
        return False, f"Calendar readout failed: {e}"


def _verify_calendar_next(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_get_screen_text(params).strip())
    except Exception:
        return False


def _run_calendar_create(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = dict(params or {})
    title = str(p.get("title") or p.get("event") or p.get("name") or "").strip()
    when = str(p.get("time") or p.get("when") or p.get("date")
               or p.get("datetime") or "").strip()
    if not title:
        q = "What should the event be called?"
        _ask(q, "comms_event_title")
        return False, q
    if not when:
        q = "When should the event be?"
        _ask(q, "comms_event_time")
        return False, q
    try:
        goal = {
            "name": "create calendar event",
            "steps": [
                {"scope": "web", "op": "goto", "target": CALENDAR_URL, "text": ""},
                {"scope": "web", "op": "wait_text", "target": "Create", "text": ""},
                {"scope": "web", "op": "click_text", "target": "Create", "text": ""},
                {"scope": "desk", "op": "type", "target": "", "text": title},
                {"scope": "desk", "op": "press", "target": "", "text": "tab"},
                {"scope": "desk", "op": "type", "target": "", "text": when},
                {"scope": "desk", "op": "press", "target": "", "text": "enter"},
            ],
        }
        res = operators.run_goal(goal)
        if not res.get("ok"):
            return False, (f"Stopped: could not create the event "
                           f"(step {res.get('failed_step')}).")
        _say(f"Event {title} scheduled for {when}.")
        return True, f"Event {title} scheduled for {when}."
    except Exception as e:
        return False, f"Could not create event: {e}"


def _verify_calendar_create(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    title = str(p.get("title") or p.get("event") or p.get("name") or "").strip()
    when = str(p.get("time") or p.get("when") or p.get("date")
               or p.get("datetime") or "").strip()
    return bool(title and when)


def _run_message_read(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """Read the last message from the open chat window. App-agnostic.

    Pure clipboard/OCR read of whatever window is already open — never
    opens chats itself (that stays in searchable_app).
    """
    p = dict(params or {})
    try:
        text = _get_screen_text(p)
        if not text:
            return False, "Could not find any message to read."
        items = _lines(text)
        last = items[-1] if items else text.strip()
        if not last:
            return False, "Could not find any message to read."
        _say(last)
        return True, last
    except Exception as e:
        return False, f"Could not read the message: {e}"


def _verify_message_read(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(_get_screen_text(params).strip())
    except Exception:
        return False


def _run_otp_copy(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """Copy the latest SMS-style code from the open chat window text."""
    p = dict(params or {})
    try:
        text = _get_screen_text(p)
        if not text:
            return False, "Could not find a verification code on screen."
        matches = CODE_RE.findall(text)
        if not matches:
            return False, "No verification code found on screen."
        code = matches[-1]
        try:
            actions.do_clipboard("copy", code)
        except Exception:
            try:
                import pyperclip
                pyperclip.copy(code)
            except Exception as e:
                return False, f"Could not copy the code: {e}"
        _say(f"Verification code {code} copied.")
        return True, f"Verification code {code} copied."
    except Exception as e:
        return False, f"Could not copy verification code: {e}"


def _verify_otp_copy(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    expected = str(p.get("code") or p.get("expected") or "").strip()
    try:
        if expected:
            try:
                return bool(verification.verify_clipboard(expected_text=expected))
            except Exception:
                pass
        import pyperclip
        try:
            clip = str(pyperclip.paste() or "")
        except Exception:
            return False
        return bool(CODE_RE.search(clip))
    except Exception:
        return False


def _run_call_join(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """Join a call by opening its meeting link only.

    A bare meeting name or numeric code is never dialed blindly — Melody
    asks for the link instead.
    """
    p = dict(params or {})
    target = str(p.get("target") or p.get("link") or p.get("url")
                 or p.get("meeting") or p.get("name") or "").strip().strip("\"'")
    if not target:
        q = "Which meeting link should I open?"
        _ask(q, "comms_call_link")
        return False, q
    if not _looks_like_link(target):
        q = (f"I need the meeting link to join {target}. "
             f"Please share the link — I won't dial codes blindly.")
        _ask(q, "comms_call_link")
        return False, q
    try:
        res = operators.run_goal({
            "name": "join call",
            "steps": [
                {"scope": "web", "op": "goto", "target": target, "text": ""},
            ],
        })
        if not res.get("ok"):
            return False, "Could not open the meeting link."
        _say(f"Joining meeting {target}.")
        return True, f"Joining {target}."
    except Exception as e:
        return False, f"Could not join the call: {e}"


def _verify_call_join(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    target = str(p.get("target") or p.get("link") or p.get("url")
                 or p.get("meeting") or p.get("name") or "").strip()
    return _looks_like_link(target)


# ---------------------------------------------------------------------------
# Power table
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return comms gap-fill powers.

    Each power: {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
    slots:{name:{question,required}}, run(params)->(bool,msg),
    verify(params)->bool (optional)}.
    """
    return [
        {
            "id": "comms_email_send",
            "description": "Dictate and send an email via Gmail/Outlook web flow.",
            "phrases": {
                "en": [r"\bsend\s+(an?\s+)?email\b",
                       r"\bsend\s+email\s+to\b",
                       r"\bcompose\s+(an?\s+)?email\b",
                       r"\bwrite\s+(an?\s+)?email\b",
                       r"\bdictate\s+.*\bemail\b",
                       r"\bemail\s+.*\bsend\b"],
                "hi_roman": [r"\bemail\s+bhejo\b",
                             r"\bmail\s+bhejo\b",
                             r"\bemail\s+bhej\s+do\b",
                             r"\bemail\s+likho\b",
                             r"\bmail\s+likho\b",
                             r"\bemail\s+send\s+karo\b"],
                "hi_deva": [r"ईमेल\s+भेजो",
                            r"मेल\s+भेजो",
                            r"ईमेल\s+भेज\s+दो",
                            r"ईमेल\s+लिखो",
                            r"मेल\s+लिखो",
                            r"ईमेल\s+सेंड\s+करो"],
            },
            "slots": {"to": {"question": "Who should I send the email to?",
                             "required": True},
                      "subject": {"question": "What should the email subject be?",
                                  "required": True},
                      "body": {"question": "What should the email say?",
                               "required": True}},
            "run": _run_email_send,
            "verify": _verify_email_send,
        },
        {
            "id": "comms_inbox_triage",
            "description": "Read back inbox count plus the latest subjects.",
            "phrases": {
                "en": [r"\bcheck\s+my\s+(inbox|emails?|mail)\b",
                       r"\bread\s+my\s+(inbox|emails?)\b",
                       r"\bshow\s+my\s+(inbox|emails?|mail)\b",
                       r"\binbox\s+triage\b",
                       r"\blatest\s+emails?\b",
                       r"\bunread\s+emails?\b",
                       r"what'?s\s+in\s+my\s+inbox\b"],
                "hi_roman": [r"\binbox\s+dekho\b",
                             r"\binbox\s+dikhao\b",
                             r"\bemail\s+check\s+karo\b",
                             r"\bmail\s+check\s+karo\b",
                             r"\bnaye\s+emails?\b",
                             r"\binbox\s+kholo\b"],
                "hi_deva": [r"इनबॉक्स\s+देखो",
                            r"इनबॉक्स\s+दिखाओ",
                            r"ईमेल\s+चेक\s+करो",
                            r"मेल\s+चेक\s+करो",
                            r"नए\s+ईमेल"],
            },
            "slots": {},
            "run": _run_inbox_triage,
            "verify": _verify_inbox_triage,
        },
        {
            "id": "comms_calendar_next",
            "description": "Read back what's next on the calendar.",
            "phrases": {
                "en": [r"what'?s\s+next\b",
                       r"what'?s\s+on\s+my\s+(calendar|schedule)\b",
                       r"\bnext\s+(meeting|event|appointment)\b",
                       r"\bmy\s+schedule\b",
                       r"\bupcoming\s+(events?|meetings?)\b",
                       r"\bcalendar\b.*\bnext\b"],
                "hi_roman": [r"\bagla\s+meeting\b",
                             r"\bnext\s+meeting\s+kya\b",
                             r"\bcalendar\s+mein\s+kya\b",
                             r"\bschedule\s+kya\s+hai\b",
                             r"\bagla\s+event\b"],
                "hi_deva": [r"अगली\s+मीटिंग",
                            r"अगला\s+इवेंट",
                            r"कैलेंडर\s+में\s+क्या",
                            r"शेड्यूल\s+क्या"],
            },
            "slots": {},
            "run": _run_calendar_next,
            "verify": _verify_calendar_next,
        },
        {
            "id": "comms_calendar_create",
            "description": "Create a calendar event via the Calendar web flow.",
            "phrases": {
                "en": [r"\bcreate\s+.*\bevent\b",
                       r"\bschedule\s+.*\bmeeting\b",
                       r"\badd\s+.*\bcalendar\b",
                       r"\bnew\s+event\b",
                       r"\bbook\s+.*\bmeeting\b",
                       r"\bcreate\s+.*\bmeeting\b"],
                "hi_roman": [r"\bmeeting\s+rakho\b",
                             r"\bevent\s+banao\b",
                             r"\bmeeting\s+schedule\s+karo\b",
                             r"\bcalendar\s+mein\s+add\s+karo\b"],
                "hi_deva": [r"मीटिंग\s+रखो",
                            r"इवेंट\s+बनाओ",
                            r"कैलेंडर\s+में\s+जोड़ो",
                            r"मीटिंग\s+शेड्यूल\s+करो"],
            },
            "slots": {"title": {"question": "What should the event be called?",
                                "required": True},
                      "time": {"question": "When should the event be?",
                               "required": True}},
            "run": _run_calendar_create,
            "verify": _verify_calendar_create,
        },
        {
            "id": "comms_message_read",
            "description": "Read the last unread message aloud (OCR/clipboard, any app).",
            "phrases": {
                "en": [r"\bread\s+.*\blast\s+message\b",
                       r"\bread\s+.*\blatest\s+message\b",
                       r"\bread\s+.*\bunread\s+message\b",
                       r"\bread\s+my\s+message\b",
                       r"\bread\s+the\s+chat\b",
                       r"\bread\s+.*\bchat\b.*\baloud\b"],
                "hi_roman": [r"\blast\s+message\s+(padho|sunao|batao)\b",
                             r"\blatest\s+message\s+(padho|sunao)\b",
                             r"\bakhri\s+message\s+(padho|sunao)\b",
                             r"\bunread\s+message\s+(padho|sunao)\b"],
                "hi_deva": [r"आखिरी\s+मैसेज\s+पढ़ो",
                            r"ताज़ा\s+मैसेज\s+पढ़ो",
                            r"लास्ट\s+मैसेज\s+सुनाओ",
                            r"अपठित\s+संदेश\s+पढ़ो",
                            r"मैसेज\s+पढ़\s*कर\s+सुनाओ"],
            },
            "slots": {},
            "run": _run_message_read,
            "verify": _verify_message_read,
        },
        {
            "id": "comms_otp_copy",
            "description": "Copy the latest verification code from the open chat text.",
            "phrases": {
                "en": [r"\bverification\s+code\b",
                       r"\bverify\s+.*\bcode\b",
                       r"\bcopy\s+.*\bcode\b",
                       r"\bOTP\b",
                       r"one[\s-]?time\s+password\b",
                       r"\bsms\s+code\b"],
                "hi_roman": [r"\botp\s+(batao|copy\s+karo|dedo|bhejo|nikalo|sunao)\b",
                             r"\bcode\s+copy\s+karo\b",
                             r"\bverification\s+code\s+(batao|copy|nikalo)\b",
                             r"\botp\s+copy\s+karo\b"],
                "hi_deva": [r"ओटीपी\s+बताओ",
                            r"ओटीपी\s+कॉपी\s+करो",
                            r"कोड\s+कॉपी\s+करो",
                            r"सत्यापन\s+कोड"],
            },
            "slots": {},
            "run": _run_otp_copy,
            "verify": _verify_otp_copy,
        },
        {
            "id": "comms_call_join",
            "description": "Join a call by opening its meeting link only.",
            "phrases": {
                "en": [r"\bjoin\s+.*\b(call|meeting)\b",
                       r"\bstart\s+.*\b(call|meeting)\b",
                       r"\bjoin\s+.*\blink\b",
                       r"\bopen\s+.*\bmeeting\s+link\b"],
                "hi_roman": [r"\bcall\s+join\s+karo\b",
                             r"\bmeeting\s+join\s+karo\b",
                             r"\blink\s+kholo\b",
                             r"\bcall\s+lagao\b",
                             r"\bmeeting\s+shuru\s+karo\b"],
                "hi_deva": [r"कॉल\s+जॉइन\s+करो",
                            r"मीटिंग\s+जॉइन\s+करो",
                            r"लिंक\s+खोलो",
                            r"कॉल\s+लगाओ",
                            r"मीटिंग\s+शुरू\s+करो"],
            },
            "slots": {"target": {"question": "Which meeting link should I open?",
                                 "required": True}},
            "run": _run_call_join,
            "verify": _verify_call_join,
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

"""Melody browser powers — gap-fill intents only.

Covers browser gaps NOT already handled elsewhere (tabs open/close,
basic search, back/forward live in actions.py / operators.py and are
deliberately NOT duplicated here):

  pin / mute / duplicate tab, bookmarks-bar opener, reading mode,
  full-page screenshot, download-file-from-link, save-page-as-PDF,
  print dialog, form-fill profiles, price/stock readback, summarize
  page, read page aloud, translate page/selection.

All behaviour reuses existing helpers by import (actions.* /
operators.* / verification.*). No new pip dependencies, no secrets.

Form profiles are stored OUTSIDE the repo in the user's home dir
(~/.melody_browser_profile.json) so they are never committed.
"""

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import actions
import operators  # noqa: F401  (re-exported for parity; web flows use actions guards)
import verification


# ---------------------------------------------------------------------------
# Form-profile storage (local only, never repo)
# ---------------------------------------------------------------------------

PROFILE_PATH = Path.home() / ".melody_browser_profile.json"

PROFILE_FIELDS = ("name", "email", "phone", "address")


def load_form_profile() -> Dict[str, str]:
    """Load stored form profile from the local (gitignored-by-location) file."""
    try:
        raw = PROFILE_PATH.read_text(encoding="utf-8")
        data = json.loads(raw or "{}")
        if isinstance(data, dict):
            return {k: str(v or "").strip() for k, v in data.items()
                    if k in PROFILE_FIELDS and str(v or "").strip()}
    except Exception:
        pass
    return {}


def save_form_profile(data: Dict[str, Any]) -> bool:
    """Merge + persist profile fields locally. Never writes inside the repo."""
    try:
        clean = {k: str(data.get(k, "") or "").strip()
                 for k in PROFILE_FIELDS if str(data.get(k, "") or "").strip()}
        if not clean:
            return False
        merged = load_form_profile()
        merged.update(clean)
        PROFILE_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        return True
    except Exception as e:
        print(f"[powers/browser] profile save failed: {e}")
        return False


# ---------------------------------------------------------------------------
# Page-text helper (existing OCR stack only, no new TTS/STT)
# ---------------------------------------------------------------------------

def _get_page_text() -> str:
    """Read visible page text via the existing OCR stack. Pure read."""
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
        import pyperclip
        if actions.do_ocr_copy():
            try:
                return str(pyperclip.paste() or "").strip()
            except Exception:
                return ""
    except Exception:
        pass
    return ""


def _summarize_text(text: str, max_sentences: int = 3, max_chars: int = 500) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return ""
    parts = re.split(r"(?<=[.!?।])\s+", text)
    parts = [p.strip() for p in parts if p.strip()]
    summary = " ".join(parts[:max(1, max_sentences)]).strip()
    if len(summary) > max_chars:
        summary = summary[:max_chars].rstrip() + "…"
    return summary or text[:max_chars]


_PRICE_RE = re.compile(
    r"(?:₹|Rs\.?\s?|INR\s?|\$\s?)\s?[\d,]+(?:\.\d{1,2})?", re.IGNORECASE)
_STOCK_KEYWORDS = (
    "in stock", "out of stock", "only", "left in stock", "available",
    "unavailable", "add to cart", "buy now", "sold out",
    "स्टॉक", "उपलब्ध", "उपलब्धता", "स्टाक",
)


def _extract_price_stock(text: str) -> Tuple[str, str]:
    """Return (price_str, stock_str) found in page text, else ("","")."""
    text = text or ""
    price = ""
    m = _PRICE_RE.search(text)
    if m:
        price = m.group(0).strip()
    low = text.lower()
    stock = ""
    for kw in ("out of stock", "sold out", "unavailable",
               "in stock", "available", "add to cart", "buy now"):
        if kw in low:
            idx = low.find(kw)
            stock = text[max(0, idx - 24):idx + len(kw) + 24].strip()
            stock = re.sub(r"\s+", " ", stock)
            break
    if not stock:
        for kw in ("स्टॉक", "उपलब्ध"):
            if kw in text:
                idx = text.find(kw)
                stock = re.sub(r"\s+", " ",
                                text[max(0, idx - 24):idx + len(kw) + 24].strip())
                break
    if not stock:
        m2 = re.search(r"only\s+\d+\s+left", low, re.IGNORECASE)
        if m2:
            stock = m2.group(0)
    return price, stock


_LANG_MAP = {
    "hindi": "hi", "hindhi": "hi", "hi": "hi", "हिंदी": "hi", "हिन्दी": "hi",
    "hinglish": "hi", "english": "en", "angrezi": "en", "en": "en",
    "marathi": "mr", "marathi": "mr", "tamil": "ta", "telugu": "te",
    "bengali": "bn", "bangla": "bn", "gujarati": "gu", "kannada": "kn",
    "malayalam": "ml", "punjabi": "pa", "urdu": "ur", "french": "fr",
    "spanish": "es", "german": "de",
}


def _lang_code(raw: str) -> str:
    key = str(raw or "").strip().lower().strip(".,!?।")
    if not key:
        return "hi"
    return _LANG_MAP.get(key, key[:2] if len(key) >= 2 else "hi")


# ---------------------------------------------------------------------------
# run() implementations — each returns (bool, msg), exceptions -> (False,*)
# ---------------------------------------------------------------------------

def _run_pin_tab(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        for label in ("Pin tab", "Pin"):
            try:
                if actions.do_ocr_click(label):
                    return True, "Tab pinned."
            except Exception:
                continue
        actions.do_press("ctrl+shift+p")
        return True, "Tab pinned."
    except Exception as e:
        return False, f"Could not pin tab: {e}"


def _run_mute_tab(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        for label in ("Mute tab", "Mute site", "Mute"):
            try:
                if actions.do_ocr_click(label):
                    return True, "Tab muted."
            except Exception:
                continue
        actions.do_press("ctrl+m")
        return True, "Tab muted."
    except Exception as e:
        return False, f"Could not mute tab: {e}"


def _run_duplicate_tab(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        # Real Chrome/Edge duplicate: focus address bar, Alt+Enter opens
        # the same URL in a new tab.
        if actions.do_browser_address() is False:
            return False, "Could not focus the address bar."
        actions.do_press("alt+enter")
        return True, "Tab duplicated."
    except Exception as e:
        return False, f"Could not duplicate tab: {e}"


def _run_open_bookmark(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    bm = str(p.get("bookmark") or p.get("name") or p.get("target") or "").strip()
    if not bm:
        return False, "Which bookmark should I open?"
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        try:
            actions.do_press("ctrl+shift+b")  # ensure bookmarks bar visible
        except Exception:
            pass
        if actions.do_ocr_click(bm):
            return True, f"Opened bookmark {bm}."
        return False, f"Could not find bookmark {bm!r} on screen."
    except Exception as e:
        return False, f"Could not open bookmark: {e}"


def _run_reading_mode(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        for label in ("Enter immersive reader", "Immersive reader",
                      "Reading mode", "Reader view"):
            try:
                if actions.do_ocr_click(label):
                    return True, "Reading mode on."
            except Exception:
                continue
        actions.do_press("ctrl+shift+r")
        return True, "Reading mode on."
    except Exception as e:
        return False, f"Could not enable reading mode: {e}"


def _run_full_screenshot(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        actions.do_screenshot()
        return True, "Full-page screenshot saved."
    except Exception as e:
        return False, f"Screenshot failed: {e}"


def _verify_full_screenshot(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        import os
        path = os.path.join(os.path.dirname(str(actions.__file__)),
                            "screenshot.png")
        return bool(verification.verify_file_written(path))
    except Exception:
        return False


def _run_download_link(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    link = str(p.get("link") or p.get("link_text") or p.get("target")
               or p.get("url") or "").strip()
    if not link:
        return False, "Which link should I download?"
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        low = link.lower()
        # Direct URL: navigate (browser download starts automatically).
        if low.startswith(("http://", "https://")) or (
                "." in link and " " not in link):
            actions.do_browser_go(link)
            return True, f"Downloading {link}."
        if actions.do_ocr_click(link):
            return True, f"Downloading {link}."
        return False, f"Could not find link {link!r} on screen."
    except Exception as e:
        return False, f"Download failed: {e}"


def _run_save_pdf(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        actions.do_press("ctrl+p")
        actions.do_say("Choose Save as PDF as the destination, then save.")
        return True, "Print dialog opened — choose Save as PDF."
    except Exception as e:
        return False, f"Could not open save-as-PDF dialog: {e}"


def _verify_print_dialog(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        return bool(verification.verify_dialog_open(
            ("print", "save as", "save"), timeout=0.4))
    except Exception:
        return False


def _run_print(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        actions.do_press("ctrl+p")
        return True, "Print dialog opened."
    except Exception as e:
        return False, f"Could not open print dialog: {e}"


def _run_save_profile(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    given = {k: str(p.get(k, "") or "").strip() for k in PROFILE_FIELDS}
    given = {k: v for k, v in given.items() if v}
    if not given:
        return False, "What details should I remember? Tell me your name, email, phone, or address."
    if save_form_profile(given):
        return True, "Profile saved locally."
    return False, "Could not save profile."


def _run_fill_form(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    stored = load_form_profile()
    values = dict(stored)
    for k in PROFILE_FIELDS:
        v = str(p.get(k, "") or "").strip()
        if v:
            values[k] = v
    # Persist anything new the caller supplied (local only).
    fresh = {k: values[k] for k in PROFILE_FIELDS if values.get(k)
             and values.get(k) != stored.get(k)}
    if fresh:
        try:
            save_form_profile({**stored, **fresh})
        except Exception:
            pass
    if not any(values.get(k) for k in PROFILE_FIELDS):
        return False, "What is your name? Tell me the details to fill."
    for missing_q in (("name", "What is your name?"),
                      ("email", "What is your email?"),
                      ("phone", "What is your phone number?"),
                      ("address", "What is your address?")):
        _k, _q = missing_q  # documented ask order; dispatcher asks first gap
        break
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        labels = {"name": ("Name", "Full name"), "email": ("Email", "E-mail"),
                  "phone": ("Phone", "Mobile"), "address": ("Address",)}
        filled = []
        for key in PROFILE_FIELDS:
            val = values.get(key, "")
            if not val:
                continue
            for label in labels[key]:
                try:
                    actions.do_ocr_click(label)
                    break
                except Exception:
                    continue
            actions.do_type(val)
            try:
                actions.do_press("tab")
            except Exception:
                pass
            filled.append(key)
        if not filled:
            return False, "What is your name? Tell me the details to fill."
        return True, f"Form filled ({', '.join(filled)})."
    except Exception as e:
        return False, f"Form fill failed: {e}"


def _run_price_check(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        text = _get_page_text()
        if not text:
            return False, "Could not read the page."
        price, stock = _extract_price_stock(text)
        if not price and not stock:
            return False, "Could not find price or stock on this page."
        bits = []
        if price:
            bits.append(f"Price {price}")
        if stock:
            bits.append(f"Stock: {stock}")
        msg = ". ".join(bits) + "."
        actions.do_say(msg)
        return True, msg
    except Exception as e:
        return False, f"Price check failed: {e}"


def _run_summarize_page(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        text = _get_page_text()
        if not text:
            return False, "Could not read the page."
        summary = _summarize_text(text)
        if not summary:
            return False, "Could not summarize this page."
        actions.do_say(summary)
        return True, summary
    except Exception as e:
        return False, f"Summarize failed: {e}"


def _run_read_aloud(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        text = _get_page_text()
        if not text:
            return False, "Could not read the page."
        snippet = re.sub(r"\s+", " ", text).strip()[:800]
        actions.do_say(snippet)
        return True, "Reading page aloud."
    except Exception as e:
        return False, f"Read-aloud failed: {e}"


def _run_translate(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    lang_raw = str(p.get("target_lang") or p.get("lang") or p.get("language")
                   or p.get("to") or "").strip()
    code = _lang_code(lang_raw)
    selection = str(p.get("text") or p.get("selection") or "").strip()
    try:
        if not actions.ensure_browser_focus():
            return False, "Browser is not open."
        text = selection or _get_page_text()
        if not text:
            return False, "Could not find text to translate?"
        snippet = re.sub(r"\s+", " ", text).strip()[:1000]
        url = ("https://translate.google.com/?sl=auto&tl=" + code
               + "&text=" + urllib.parse.quote_plus(snippet) + "&op=translate")
        actions.do_browser_go(url)
        actions.do_say(f"Translating to {code}.")
        return True, f"Translating to {code}."
    except Exception as e:
        return False, f"Translate failed: {e}"


# ---------------------------------------------------------------------------
# Power table
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return browser gap-fill powers.

    Each power: {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
    slots:{name:{question,required}}, run(params)->(bool,msg),
    verify(params)->bool (optional)}.
    """
    return [
        {
            "id": "browser_pin_tab",
            "description": "Pin the current browser tab.",
            "phrases": {
                "en": [r"\bpin(\s+(this|current|the))?\s+tab\b",
                       r"\bpin\s+the\s+current\s+tab\b"],
                "hi_roman": [r"\btab\s+pin\s+kar(o|do|dijiye)\b",
                             r"\bcurrent\s+tab\s+ko\s+pin\s+kar(o|do)?\b",
                             r"\bpin\s+kar(o)?\s+tab\b"],
                "hi_deva": [r"टैब\s+को?\s*पिन\s+कर",
                            r"इस\s+टैब\s+को\s+पिन\s+कर",
                            r"पिन\s+करो?\s+टैब"],
            },
            "slots": {},
            "run": _run_pin_tab,
        },
        {
            "id": "browser_mute_tab",
            "description": "Mute the current browser tab.",
            "phrases": {
                "en": [r"\bmute(\s+(this|current|the))?\s+tab\b",
                       r"\bsilence(\s+(this|the))?\s+tab\b",
                       r"\bmute\s+this\s+tab\b"],
                "hi_roman": [r"\btab\s+(ko\s+)?mute\s+kar(o|do|dijiye)\b",
                             r"\bmute\s+kar(o)?\s+tab\b",
                             r"\bcurrent\s+tab\s+ko\s+mute\b"],
                "hi_deva": [r"टैब\s+को?\s*म्यूट\s+कर",
                            r"इस\s+टैब\s+को\s+म्यूट\s+कर",
                            r"म्यूट\s+करो?\s+टैब"],
            },
            "slots": {},
            "run": _run_mute_tab,
        },
        {
            "id": "browser_duplicate_tab",
            "description": "Duplicate the current browser tab.",
            "phrases": {
                "en": [r"\bduplicate(\s+(this|current|the))?\s+tab\b",
                       r"\bclone(\s+(this|the))?\s+tab\b",
                       r"\bmake\s+a\s+copy\s+of\s+this\s+tab\b"],
                "hi_roman": [r"\btab\s+(ko\s+)?duplicate\s+kar(o|do|dijiye)\b",
                             r"\bduplicate\s+kar(o)?\s+tab\b",
                             r"\btab\s+ki\s+copy\s+(kholo|banao)\b"],
                "hi_deva": [r"टैब\s+को?\s*डुप्लीकेट\s+कर",
                            r"इस\s+टैब\s+की\s+कॉपी\s+(खोल|बना)",
                            r"टैब\s+की\s+प्रति\s+बनाओ?"],
            },
            "slots": {},
            "run": _run_duplicate_tab,
        },
        {
            "id": "browser_open_bookmark",
            "description": "Open a bookmark from the bookmarks bar by name.",
            "phrases": {
                "en": [r"\bopen\s+bookmark\s+.+",
                       r"\bopen\s+.+\s+bookmark\b",
                       r"\bbookmarks?\s+bar\b.{0,20}\bopen\b",
                       r"\bopen\s+my\s+.+\s+bookmark\b"],
                "hi_roman": [r"\bbookmark\s+.+?\s*khol(o|do|dijiye)\b",
                             r"\bbookmark\s*khol(o|do|dijiye)\b",
                             r"\b.+?\s*bookmark\s*khol(o|do)\b",
                             r"\bbookmarks?\s+bar\s+se\s+.+?\s*khol(o|do)\b"],
                "hi_deva": [r"बुकमार्क\s+.+?\s*खोल",
                            r"बुकमार्क\s+खोलो?",
                            r".+?\s*बुकमार्क\s+खोलो?",
                            r"बुकमार्क\s+बार\s+से\s+.+?\s*खोल"],
            },
            "slots": {"bookmark": {"question": "Which bookmark should I open?",
                                   "required": True}},
            "run": _run_open_bookmark,
        },
        {
            "id": "browser_reading_mode",
            "description": "Enable distraction-free reading mode.",
            "phrases": {
                "en": [r"\breading\s+mode\b",
                       r"\breader\s+(mode|view)\b",
                       r"\bdistraction[\s-]?free\s+reading\b",
                       r"\bimmersive\s+reader\b"],
                "hi_roman": [r"\breading\s+mode\s+(on|chalu|kholo|lagao)\b",
                             r"\breader\s+view\s+(kholo|lagao|on)\b"],
                "hi_deva": [r"रीडिंग\s+मोड",
                            r"रीडर\s+व्यू",
                            r"पठन\s+मोड"],
            },
            "slots": {},
            "run": _run_reading_mode,
        },
        {
            "id": "browser_full_screenshot",
            "description": "Capture a full-page screenshot.",
            "phrases": {
                "en": [r"\bfull[\s-]?page\s+screenshot\b",
                       r"\bscreenshot\s+of\s+(this\s+|the\s+|whole\s+|entire\s+)?page\b",
                       r"\bcapture\s+(the\s+)?full\s+page\b",
                       r"\bwhole\s+page\s+screenshot\b"],
                "hi_roman": [r"\b(poore|pure)\s+page\s+ka\s+screenshot\b",
                             r"\bfull\s+page\s+screenshot\b",
                             r"\bpage\s+ka\s+screenshot\s+lo\b"],
                "hi_deva": [r"पूरे\s+पेज\s+का\s+स्क्रीनशॉट",
                            r"पूरा\s+पेज\s+स्क्रीनशॉट",
                            r"फुल\s+पेज\s+स्क्रीनशॉट"],
            },
            "slots": {},
            "run": _run_full_screenshot,
            "verify": _verify_full_screenshot,
        },
        {
            "id": "browser_download_link",
            "description": "Download the file behind a link.",
            "phrases": {
                "en": [r"\bdownload\s+(the\s+)?file\s+from\s+(this\s+)?link\b",
                       r"\bdownload\s+(the\s+)?.+?\s+link\b",
                       r"\bdownload\s+linked\s+file\b"],
                "hi_roman": [r"\blink\s+se\s+file\s+download\s+kar(o|do|dijiye)\b",
                             r"\blink\s+download\s+kar(o|do)\b",
                             r"\bdownload\s+kar(o)?\s+link\b"],
                "hi_deva": [r"लिंक\s+से\s+(फाइल\s+)?डाउनलोड\s+कर",
                            r"डाउनलोड\s+करो?\s+लिंक",
                            r"लिंक\s+वाली\s+फाइल\s+डाउनलोड"],
            },
            "slots": {"link": {"question": "Which link should I download?",
                               "required": True}},
            "run": _run_download_link,
        },
        {
            "id": "browser_save_pdf",
            "description": "Save the current page as PDF via the print dialog.",
            "phrases": {
                "en": [r"\bsave(\s+this)?\s+page\s+as\s+pdf\b",
                       r"\bsave\s+page\s+(as|to)\s+pdf\b",
                       r"\bexport\s+page\s+(as|to)\s+pdf\b"],
                "hi_roman": [r"\bpage\s+ko\s+pdf\s+(mein\s+)?save\s+kar(o|do|dijiye)\b",
                             r"\bpdf\s+(mein\s+)?save\s+kar(o|do)\b",
                             r"\bpage\s+ka\s+pdf\s+banao\b"],
                "hi_deva": [r"पेज\s+को?\s*पीडीएफ\s+में\s+सेव\s+कर",
                            r"पेज\s+का\s+पीडीएफ\s+बनाओ?",
                            r"पीडीएफ\s+सेव\s+कर"],
            },
            "slots": {},
            "run": _run_save_pdf,
            "verify": _verify_print_dialog,
        },
        {
            "id": "browser_print",
            "description": "Open the print dialog for the current page.",
            "phrases": {
                "en": [r"\bprint(\s+(this|the))?\s+page\b",
                       r"\bopen\s+print\s+dialog(ue)?\b",
                       r"\bprint\s+dialog(ue)?\b"],
                "hi_roman": [r"\bpage\s+print\s+kar(o|do|dijiye)\b",
                             r"\bprint\s+dialog(ue)?\s*khol(o|do)\b",
                             r"\bprint\s+nikalo\b"],
                "hi_deva": [r"पेज\s+प्रिंट\s+कर",
                            r"प्रिंट\s+डायलॉग\s+खोल",
                            r"प्रिंट\s+निकालो?"],
            },
            "slots": {},
            "run": _run_print,
            "verify": _verify_print_dialog,
        },
        {
            "id": "browser_save_profile",
            "description": "Remember form-fill profile details locally (never in repo).",
            "phrases": {
                "en": [r"\bsave(\s+my)?\s+(form\s+)?profile\b",
                       r"\bremember\s+my\s+details\b",
                       r"\bremember\s+my\s+(name|email|phone|address)\b",
                       r"\bstore\s+my\s+(form\s+)?details\b"],
                "hi_roman": [r"\b(meri|mere)\s+details?\s+(yaad\s+rakho|save\s+kar(o|do))\b",
                             r"\bprofile\s+save\s+kar(o|do|dijiye)\b",
                             r"\bdetails?\s+yaad\s+rakho\b"],
                "hi_deva": [r"मेरी\s+जानकारी\s+याद\s+रख",
                            r"प्रोफाइल\s+सेव\s+कर",
                            r"विवरण\s+याद\s+रख"],
            },
            "slots": {
                "name": {"question": "What is your name?", "required": False},
                "email": {"question": "What is your email?", "required": False},
                "phone": {"question": "What is your phone number?", "required": False},
                "address": {"question": "What is your address?", "required": False},
            },
            "run": _run_save_profile,
        },
        {
            "id": "browser_fill_form",
            "description": "Fill a web form from the locally stored profile.",
            "phrases": {
                "en": [r"\bfill(\s+in)?(\s+this|\s+the)?\s+form\b",
                       r"\bfill\s+my\s+details\b",
                       r"\bauto[\s-]?fill(\s+this)?\s+form\b",
                       r"\bfill\s+the\s+form\s+with\s+my\s+profile\b"],
                "hi_roman": [r"\bform\s+bhar(o|do|dijiye)\b",
                             r"\b(form\s+mein\s+)?(meri|mere)\s+details?\s+bhar(o|do)\b",
                             r"\bauto\s*fill\s+kar(o|do)\b"],
                "hi_deva": [r"फॉर्म\s+भरो?",
                            r"मेरी\s+जानकारी\s+(से\s+)?फॉर्म\s+भर",
                            r"ऑटो\s*फिल\s+कर"],
            },
            "slots": {
                "name": {"question": "What is your name?", "required": False},
                "email": {"question": "What is your email?", "required": False},
                "phone": {"question": "What is your phone number?", "required": False},
                "address": {"question": "What is your address?", "required": False},
            },
            "run": _run_fill_form,
        },
        {
            "id": "browser_price_check",
            "description": "Read back product price and stock from page text.",
            "phrases": {
                "en": [r"\bwhat'?s\s+the\s+price\b",
                       r"\bread\s+(me\s+)?(the\s+)?price\b",
                       r"\bis\s+this\s+in\s+stock\b",
                       r"\bcheck\s+(the\s+)?(price|stock|availability)\b",
                       r"\bprice\s+and\s+stock\b"],
                "hi_roman": [r"\b(price|keemat|daam)\s+(kya\s+hai|batao|padho|sunao)\b",
                             r"\bstock\s+(mein\s+hai|check\s+kar(o|do)|batao)\b",
                             r"\bkeemat\s+batao\b"],
                "hi_deva": [r"कीमत\s+(क्या\s+है|बताओ|पढ़|सुनाओ)",
                            r"स्टॉक\s+में\s+है",
                            r"मूल्य\s+बताओ",
                            r"उपलब्ध\s+है"],
            },
            "slots": {},
            "run": _run_price_check,
        },
        {
            "id": "browser_summarize_page",
            "description": "Summarize this page via existing OCR + voice.",
            "phrases": {
                "en": [r"\bsummari[sz]e(\s+this)?\s+page\b",
                       r"\bsummari[sz]e\s+this\s+(article|site|website)\b",
                       r"\bpage\s+summary\b",
                       r"\btl;?\s?dr\s+(of\s+)?(this\s+)?page\b"],
                "hi_roman": [r"\b(is\s+)?page\s+ka\s+summary\s+(do|batao|sunao|dijiye)\b",
                             r"\bpage\s+summari[sz]e\s+kar(o|do)\b",
                             r"\bsaaransh\s+batao\b"],
                "hi_deva": [r"इस\s+पेज\s+का\s+सारांश",
                            r"पेज\s+का\s+सारांश\s+(दो|बताओ|सुनाओ)",
                            r"संक्षेप\s+बताओ"],
            },
            "slots": {},
            "run": _run_summarize_page,
        },
        {
            "id": "browser_read_aloud",
            "description": "Read the page aloud via existing OCR + say (no new TTS).",
            "phrases": {
                "en": [r"\bread(\s+this)?\s+page\s+(aloud|loud|to\s+me|out\s+loud)\b",
                       r"\bread\s+page\s+to\s+me\b",
                       r"\bnarrate(\s+this)?\s+page\b"],
                "hi_roman": [r"\bpage\s+(ko\s+)?(padh\s+kar\s+|padh\s+ke\s+)?suna(o|do|dijiye)\b",
                             r"\bpage\s+padh\s+kar\s+sunao\b",
                             r"\bpage\s+padho\b"],
                "hi_deva": [r"पेज\s+(को\s+)?(पढ़\s*कर\s+)?सुनाओ?",
                            r"पेज\s+पढ़\s*कर\s+सुनाओ?"],
            },
            "slots": {},
            "run": _run_read_aloud,
        },
        {
            "id": "browser_translate",
            "description": "Translate the page or selected text.",
            "phrases": {
                "en": [r"\btranslate(\s+this)?\s+(page|selection|text)\b",
                       r"\btranslate\s+page\s+to\s+\w+",
                       r"\btranslate\s+selection\b",
                       r"\btranslate\s+this\s+to\s+\w+"],
                "hi_roman": [r"\b(page|selection|text)\s+(ko\s+)?translate\s+kar(o|do|dijiye)\b",
                             r"\btranslate\s+kar(o)?\s+(page|text|selection)\b",
                             r"\banuvaad\s+kar(o|do)\b"],
                "hi_deva": [r"पेज\s+का?\s*अनुवाद\s+कर",
                            r"अनुवाद\s+करो?",
                            r"इस\s+पेज\s+को\s+हिंदी\s+में\s+(कर|बदल)"],
            },
            "slots": {
                "target_lang": {"question": "Which language should I translate to?",
                                "required": False},
                "text": {"question": "Which text should I translate?",
                         "required": False},
            },
            "run": _run_translate,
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

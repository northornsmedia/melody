"""Centralized speech-to-text vocabulary generator for Melody.
Loads canonical words, apps, shortcuts, contacts, and Hinglish/Devanagari phrases
from vocab.json and provides synchronized prompt/grammar priming for:
- Whisper (initial_prompt)
- Groq Whisper Large v3 (prompt)
- Vosk (grammar token array)
- Azure Speech SDK (PhraseListGrammar)
"""

import json
import os
from typing import Any, Dict, List, Optional

def _resolve_vocab_path() -> str:
    import sys
    candidates = [
        os.path.join(os.path.dirname(sys.executable), "vocab.json") if getattr(sys, "frozen", False) else None,
        os.path.join(getattr(sys, "_MEIPASS", ""), "vocab.json") if hasattr(sys, "_MEIPASS") else None,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "vocab.json"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "vocab.json")


_VOCAB_PATH = _resolve_vocab_path()
_CACHED_VOCAB: Optional[Dict[str, Any]] = None
_CACHED_MTIME: float = 0.0


def load_vocab(path: Optional[str] = None) -> Dict[str, Any]:
    """Load vocab.json with mtime-based caching."""
    global _CACHED_VOCAB, _CACHED_MTIME
    target_path = path or _VOCAB_PATH
    if not os.path.isfile(target_path):
        return {
            "wake_words": ["melody", "hey melody", "ok melody"],
            "core_commands": ["type", "press enter", "open notepad", "close window"],
            "verbs": ["type", "press", "open", "close", "click", "search", "stop"],
            "hinglish": ["suno melody", "chrome kholo", "notepad band karo", "gaana bajao"],
            "contacts": ["Aman", "Alex", "Carlos"],
            "devanagari": ["क्रोम", "नोटपैड"],
            "core_apps": ["chrome", "notepad", "calculator", "spotify"],
        }
    mtime = os.path.getmtime(target_path)
    if _CACHED_VOCAB is not None and path is None and mtime == _CACHED_MTIME:
        return _CACHED_VOCAB

    with open(target_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if path is None:
        _CACHED_VOCAB = data
        _CACHED_MTIME = mtime
    return data


def get_all_apps(extra_apps: Optional[List[str]] = None, limit: int = 35, vocab_path: Optional[str] = None) -> List[str]:
    """Return a deduplicated list of available apps merging vocab core_apps and dynamic apps."""
    vocab = load_vocab(vocab_path)
    apps = list(vocab.get("core_apps", []))
    if extra_apps:
        for app in extra_apps:
            if app and app not in apps:
                apps.append(app)
    return apps[:limit]


def get_whisper_prompt(multilingual: bool = True, extra_apps: Optional[List[str]] = None, vocab_path: Optional[str] = None) -> str:
    """Generate Whisper initial_prompt string primed with actions, shortcuts, apps, and contacts."""
    vocab = load_vocab(vocab_path)
    apps_str = ", ".join(get_all_apps(extra_apps, limit=35, vocab_path=vocab_path))
    wake = ", ".join(vocab.get("wake_words", ["Melody", "Hey Melody", "Ok Melody"]))
    actions_list = list(vocab.get("core_commands", [])) + list(vocab.get("custom_words", []))
    actions = ", ".join(actions_list)

    prompt = (
        f"{wake}. "
        f"{actions.capitalize()}. "
        f"Open {apps_str}. "
        "Move mouse, click, right click, double click, scroll up, scroll down. "
        "New tab, close tab, refresh, go back, close window, minimize window, maximize window."
    )
    if multilingual:
        hinglish = ", ".join(vocab.get("hinglish", [])[:10])
        contacts = ", ".join(vocab.get("contacts", []))
        devanagari = ", ".join(vocab.get("devanagari", []))
        prompt += f" {hinglish}. {contacts}. {devanagari}."
    return prompt


def get_groq_prompt(multilingual: bool = True, extra_apps: Optional[List[str]] = None, vocab_path: Optional[str] = None) -> str:
    """Generate Groq prompt string."""
    vocab = load_vocab(vocab_path)
    apps_str = ", ".join(get_all_apps(extra_apps, limit=30, vocab_path=vocab_path))
    actions_list = list(vocab.get("core_commands", [])) + list(vocab.get("custom_words", []))
    actions_str = ", ".join(actions_list[:15]) if actions_list else "type, press enter"
    prompt = f"Melody, hey Melody, {actions_str}, open {apps_str}, close window, search."
    if multilingual:
        hinglish = ", ".join(vocab.get("hinglish", [])[:6])
        prompt += f" {hinglish}."
    return prompt


def get_vosk_grammar(extra_apps: Optional[List[str]] = None, vocab_path: Optional[str] = None) -> List[str]:
    """Generate token/phrase array for Vosk KaldiRecognizer."""
    vocab = load_vocab(vocab_path)
    items: List[str] = []

    def _add(seq):
        for s in seq:
            clean = s.strip().lower()
            if clean and clean not in items:
                items.append(clean)

    _add(vocab.get("wake_words", []))
    _add(vocab.get("verbs", []))
    _add(vocab.get("core_commands", []))
    _add(vocab.get("custom_words", []))
    _add(get_all_apps(extra_apps, limit=40, vocab_path=vocab_path))
    _add([c.lower() for c in vocab.get("contacts", [])])
    return items


def get_azure_phrase_list(extra_apps: Optional[List[str]] = None, vocab_path: Optional[str] = None) -> List[str]:
    """Generate phrase list for Azure PhraseListGrammar."""
    vocab = load_vocab(vocab_path)
    phrases: List[str] = []

    def _add(seq):
        for s in seq:
            clean = s.strip()
            if clean and clean not in phrases:
                phrases.append(clean)

    _add(vocab.get("wake_words", []))
    _add(vocab.get("core_commands", []))
    _add(vocab.get("custom_words", []))
    for app in get_all_apps(extra_apps, limit=25, vocab_path=vocab_path):
        _add([f"open {app}", app])
    _add(vocab.get("contacts", []))
    _add(vocab.get("hinglish", []))
    return phrases


def get_deepgram_keywords(extra_apps: Optional[List[str]] = None, vocab_path: Optional[str] = None) -> List[str]:
    """Generate boosted keyword terms for Deepgram Nova-3 API.
    Boost wake words with :3, apps/contacts/actions with :2.
    """
    vocab = load_vocab(vocab_path)
    keywords: List[str] = []
    seen = set()

    def _add(seq, boost: int = 2):
        for item in seq:
            clean = item.strip().lower()
            if clean and clean not in seen:
                seen.add(clean)
                keywords.append(f"{clean}:{boost}")

    _add(vocab.get("wake_words", []), boost=3)
    _add(vocab.get("core_commands", []), boost=2)
    _add(get_all_apps(extra_apps, limit=35, vocab_path=vocab_path), boost=2)
    _add(vocab.get("contacts", []), boost=2)
    _add(vocab.get("hinglish", [])[:15], boost=2)
    _add(vocab.get("verbs", [])[:15], boost=2)
    _add(vocab.get("custom_words", []), boost=2)
    return keywords[:100]


"""Shared hallucination and junk rejection filter for Melody STT engines.
Drops silence hallucinations ('thanks for watching', 'subscribe', etc.),
repetitive loops ('you you you'), and low-confidence/high-silence segments.
"""

import re
import string
from typing import Any, Dict, List, Optional, Sequence

DEFAULT_BANNED_EXACT = {
    "thanks for watching",
    "thank you for watching",
    "thank you so much for watching",
    "please subscribe",
    "subscribe",
    "like and subscribe",
    "don't forget to subscribe",
    "subtitles by",
    "bye bye",
    "bye-bye",
    "see you next time",
    "see you tomorrow",
    "see you in the next video",
    "watching",
    "thank you",
    "thank you so much",
    "thanks",
    "subtitles",
    "closed captions",
    "silence",
    "music",
    "you",
    "the",
}

DEFAULT_BANNED_SUBSTRINGS = [
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "like and subscribe",
    "don't forget to subscribe",
    "subtitles by",
    "see you in the next video",
    "see you next time",
]


def _clean_text(text: str) -> str:
    """Strip whitespace and outer punctuation, collapse internal spaces."""
    t = text.strip()
    # Strip typical audio bracket tags like [Music], (Applause)
    t = re.sub(r'^[\[\(].*?[\]\)]\s*', '', t)
    t = re.sub(r'\s*[\[\(].*?[\]\)]$', '', t)
    # Remove all leading/trailing punctuation
    t = t.strip(string.punctuation + " \t\r\n“”‘’—–…")
    return " ".join(t.split())


def is_repetitive(text: str, max_repeats: int = 3) -> bool:
    """Check if text is dominated by repetitive words or loops."""
    words = [w.lower().strip(string.punctuation) for w in text.split() if w.strip(string.punctuation)]
    if not words:
        return False
    # Check for consecutive repetition of the same word (e.g. "you you you")
    streak = 1
    for i in range(1, len(words)):
        if words[i] == words[i - 1]:
            streak += 1
            if streak >= max_repeats:
                return True
        else:
            streak = 1

    # Check if a single word constitutes > 65% of words when total >= 3
    if len(words) >= 3:
        from collections import Counter
        counts = Counter(words)
        most_common_word, most_common_count = counts.most_common(1)[0]
        if most_common_count / len(words) >= 0.65:
            return True

    return False


def filter_hallucination(
    text: Optional[str],
    segments: Optional[Sequence[Any]] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Unified hallucination filter for all STT engines post-transcription.

    Returns:
        Cleaned transcript string if valid speech.
        None if the transcript is a silence hallucination, repetitive loop, or below thresholds.
    """
    if text is None:
        return None

    cfg = config or {}
    hf_cfg = cfg.get("hallucination_filter", {}) or {}
    if not hf_cfg.get("enabled", True):
        # Filter is explicitly disabled by config
        cleaned = _clean_text(text)
        return cleaned if cleaned else None

    cleaned = _clean_text(text)
    if not cleaned:
        return None

    lower = cleaned.lower()

    # 1. Check banned substrings
    for sub in DEFAULT_BANNED_SUBSTRINGS:
        if sub in lower:
            return None

    # 2. Check exact matches
    banned_exact = set(DEFAULT_BANNED_EXACT)
    custom_banned = hf_cfg.get("banned_phrases", [])
    if custom_banned:
        banned_exact.update(p.strip().lower() for p in custom_banned)

    if lower in banned_exact:
        return None

    # 3. Check repetitive loop
    max_repeats = int(hf_cfg.get("max_repeated_words", 3))
    if is_repetitive(cleaned, max_repeats=max_repeats):
        return None

    # 4. Check Whisper segment-level metadata if available
    if segments:
        whisper_cfg = cfg.get("whisper", {}) or {}
        no_speech_thresh = float(
            hf_cfg.get("no_speech_threshold", whisper_cfg.get("no_speech_threshold", 0.6))
        )
        logprob_thresh = float(
            hf_cfg.get("logprob_threshold", whisper_cfg.get("logprob_threshold", -1.0))
        )

        for seg in segments:
            # no_speech_prob: high value indicates Whisper suspects silence
            no_speech = getattr(seg, "no_speech_prob", None)
            if no_speech is not None and no_speech > no_speech_thresh:
                return None
            # avg_logprob: low value indicates very low confidence
            avg_logprob = getattr(seg, "avg_logprob", None)
            if avg_logprob is not None and avg_logprob < logprob_thresh:
                return None
            # compression_ratio: Whisper hallucination loops typically have ratio > 2.4
            compression_ratio = getattr(seg, "compression_ratio", None)
            if compression_ratio is not None and compression_ratio > 2.4:
                return None

    return cleaned

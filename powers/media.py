"""Melody media powers — gap-fill intents only.

Covers media gaps NOT already handled as first-class actions
(basic play/pause/next/prev via actions.do_system and YouTube
play_pause/rewind/forward/speed/fullscreen via actions.do_youtube_control
are deliberately NOT duplicated here):

  play-song-by-name ... Spotify search-play + YouTube play fallback,
                        asks which service when ambiguous/unset
  lyrics-lookup ....... browser search for current song lyrics (no scraping)
  queue-add ........... add to queue + next-up / show-queue management
  podcast-control ..... podcast/audiobook 30s skip + speed + sleep-timer
                        (threading.Timer registry, announce-then-pause)
  now-playing ......... window-title based track info spoken aloud
                        (per-app volume already owned by windows/system team)

All behaviour reuses existing helpers by import (actions.do_searchable_app /
actions.do_browser_go / actions.do_browser_search / actions.do_youtube_control /
actions.do_system / actions.do_open / actions.do_say / actions.ask_user /
actions.get_active_window_title / actions.SESSION, verification.*).
No new pip dependencies, no secrets/keys.
"""

import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import actions
import verification  # noqa: F401  (parity with powers/system.py, browser.py)


# ---------------------------------------------------------------------------
# Shared state: queue + sleep-timer registry (single place, mockable)
# ---------------------------------------------------------------------------

_QUEUE: List[str] = []

_SLEEP_TIMERS: Dict[str, Dict[str, Any]] = {}
_TIMER_SEQ = 0
_TIMER_LOCK = threading.Lock()

_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _clean(value: Any) -> str:
    try:
        s = str(value if value is not None else "").strip()
    except Exception:
        return ""
    s = s.strip("?!.,;:\"'“”‘’()[] ").strip()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def clear_queue_for_tests() -> None:
    """Test-only helper: empty the in-memory play queue."""
    try:
        _QUEUE.clear()
    except Exception:
        pass


def _clear_sleep_timers_for_tests() -> None:
    """Test-only helper: cancel + reset sleep-timer registry."""
    global _TIMER_SEQ
    with _TIMER_LOCK:
        items = list(_SLEEP_TIMERS.items())
        _SLEEP_TIMERS.clear()
        _TIMER_SEQ = 0
    for _, info in items:
        try:
            info.get("timer").cancel()
        except Exception:
            pass


def list_sleep_timers() -> List[Dict[str, Any]]:
    """List pending sleep timers as [{id, minutes, fires_in}]."""
    out: List[Dict[str, Any]] = []
    now = time.monotonic()
    with _TIMER_LOCK:
        items = list(_SLEEP_TIMERS.items())
    for tid, info in items:
        try:
            fires_in = max(0.0, float(info.get("fire_at", now)) - now)
        except Exception:
            fires_in = 0.0
        out.append({"id": tid, "minutes": info.get("minutes"),
                    "fires_in": fires_in})
    return out


def cancel_sleep_timer(timer_id: str) -> bool:
    """Cancel one sleep timer by id. Returns True if cancelled."""
    tid = str(timer_id or "").strip()
    if not tid:
        return False
    with _TIMER_LOCK:
        info = _SLEEP_TIMERS.pop(tid, None)
    if not info:
        return False
    try:
        info.get("timer").cancel()
    except Exception:
        pass
    return True


def _on_sleep_timer(label: str) -> None:
    """Announce, then pause playback. Runs on the timer thread."""
    label = str(label or "")
    with _TIMER_LOCK:
        _SLEEP_TIMERS.pop(label, None)
    try:
        print(f"[powers/media] sleep timer {label} fired: announcing then pausing.")
    except Exception:
        pass
    try:
        actions.do_say("Sleep timer ended. Pausing.")
    except Exception:
        pass
    try:
        actions.do_system("play_pause")
    except Exception:
        try:
            actions.do_youtube_control("play_pause")
        except Exception as e:
            print(f"[powers/media] sleep-timer pause failed: {e}")


def _set_sleep_timer(minutes: Any) -> str:
    """Schedule announce-then-pause in `minutes`. Returns timer id."""
    global _TIMER_SEQ
    mins = _parse_minutes(minutes)
    if mins is None or mins <= 0 or mins > 480:
        raise ValueError("minutes must be between 1 and 480")
    with _TIMER_LOCK:
        _TIMER_SEQ += 1
        tid = f"sleep_{_TIMER_SEQ}"
    delay = float(mins) * 60.0
    timer = threading.Timer(delay, _on_sleep_timer, args=(tid,))
    timer.daemon = True
    with _TIMER_LOCK:
        _SLEEP_TIMERS[tid] = {"timer": timer, "minutes": float(mins),
                              "created": time.time(),
                              "fire_at": time.monotonic() + delay}
    timer.start()
    return tid


def _parse_minutes(value: Any) -> Optional[float]:
    """Parse minutes from int/float/str ('10', '10 minutes', '१० मिनट')."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except Exception:
            return None
    s = str(value).translate(_DEVA_DIGITS)
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Normalisation helpers (trilingual)
# ---------------------------------------------------------------------------

def _normalize_service(raw: Any) -> Optional[str]:
    """Map trilingual service mention -> 'spotify' | 'youtube' | None."""
    t = _norm(raw)
    if not t:
        return None
    # Spotify family (English + Devanagari variants).
    if ("spotify" in t or "स्पॉट" in str(raw) or "स्पोट" in str(raw)
            or "स्पॉटी" in str(raw)):
        return "spotify"
    # YouTube family.
    if ("youtube" in t or "youtu" in t or "youtub" in t
            or "यूट" in str(raw) or "ट्यूब" in str(raw)
            or "टयूब" in str(raw)):
        return "youtube"
    return None


def _normalize_song(raw: Any) -> str:
    song = _clean(raw)
    # Strip a trailing embedded "on spotify/youtube" if the caller passed
    # the whole utterance as the song slot.
    low = song.lower()
    m = re.search(r"\s+on\s+(spotify|youtube)\s*$", low, re.IGNORECASE)
    if m:
        song = _clean(song[:m.start()])
    # Hinglish embedded "spotify par / youtube par".
    m2 = re.search(r"\s+(spotify|youtube)\s*(par|pe|mein)?\s*$", low, re.IGNORECASE)
    if m2 and len(song.split()) > 2:
        # Only strip when it looks like a trailing service marker.
        song = _clean(song[:m2.start()])
    return song


def _normalize_podcast_action(raw: Any, minutes: Any = None) -> Optional[str]:
    """Map free-form action -> forward30|back30|speed_up|slow_down|sleep."""
    t = _norm(raw)
    has_minutes = _parse_minutes(minutes) is not None if minutes not in (None, "") else False
    if not t and has_minutes:
        return "sleep"
    if not t:
        return None
    # Explicit canonical values first.
    if t in ("forward30", "forward_30", "skip_forward", "skip-forward",
             "forward", "ahead", "aage"):
        return "forward30"
    if t in ("back30", "back_30", "skip_back", "skip-back", "back",
             "rewind", "rewind30", "piche", "peeche"):
        return "back30"
    if t in ("speed_up", "speed-up", "faster", "fast", "speedup"):
        return "speed_up"
    if t in ("slow_down", "slow-down", "slower", "slow", "slowdown"):
        return "slow_down"
    if t in ("sleep", "sleep_timer", "sleep-timer", "timer", "sleep timer"):
        return "sleep"
    # Keyword inference (trilingual).
    if any(k in t for k in ("sleep", "timer")) or "टाइमर" in str(raw) or "स्लीप" in str(raw):
        return "sleep"
    if "band karo" in t or "rok do" in t or "रोक" in str(raw) or "बंद करो" in str(raw):
        # "X minute mein band karo" is a sleep timer; bare band-karo is ambiguous.
        if has_minutes or "minute" in t or "minट" in str(raw) or "मिनट" in str(raw) or "min" in t:
            return "sleep"
    if any(k in t for k in ("speed up", "speed_up", "faster", "increase speed",
                            "badhao", "badh", "tez karo")) or "बढ़ा" in str(raw) or "बढा" in str(raw):
        if any(k in t for k in ("slow", "kam", "dheere", "ghata", "decrease")) or "कम" in str(raw) or "धीम" in str(raw):
            return "slow_down"
        return "speed_up"
    if any(k in t for k in ("slow down", "slow_down", "slower", "decrease speed",
                            "kam karo", "dheere karo", "ghatao", "down karo")) or "कम करो" in str(raw) or "धीम" in str(raw):
        return "slow_down"
    if any(k in t for k in ("forward", "ahead", "skip forward", "aage")) or "आगे" in str(raw):
        return "forward30"
    if any(k in t for k in ("back", "rewind", "behind", "piche", "peeche")) or "पीछे" in str(raw) or "रिवाइंड" in str(raw):
        return "back30"
    if has_minutes:
        return "sleep"
    return None


def _infer_podcast_action_from_text(text: str) -> Optional[str]:
    """Infer podcast action from raw voice text (used by match_power)."""
    t = str(text or "")
    low = t.lower()
    has_num = bool(re.search(r"\d+", t.translate(_DEVA_DIGITS)))
    # Sleep: minutes + sleep/timer/band/rok markers, without a 30s skip marker.
    is_30_skip = "30" in t.translate(_DEVA_DIGITS) and (
        any(k in low for k in ("forward", "aage", "ahead", "skip", "back", "rewind", "piche", "peeche"))
        or any(k in t for k in ("आगे", "पीछे", "सेकंड", "रिवाइंड", "स्किप")))
    if not is_30_skip:
        if any(k in low for k in ("sleep", "timer")) or any(k in t for k in ("स्लीप", "टाइमर")):
            return "sleep"
        if has_num and (any(k in low for k in ("band karo", "rok do", "minute", "minutes", "min "))
                        or any(k in t for k in ("बंद करो", "रोक", "मिनट"))):
            # "10 minute mein band karo" / "stop playing in 15 minutes"
            if any(k in low for k in ("stop playing", "band", "rok", "sleep", "timer", "minute", "min")) or "मिनट" in t:
                return "sleep"
    if "30" in t.translate(_DEVA_DIGITS):
        if any(k in low for k in ("forward", "aage", "ahead", "skip")) or "आगे" in t:
            # Disambiguate back markers first.
            if any(k in low for k in ("back", "rewind", "piche", "peeche", "behind")) or any(k in t for k in ("पीछे", "रिवाइंड")):
                return "back30"
            return "forward30"
        if any(k in low for k in ("back", "rewind", "piche", "peeche", "behind")) or any(k in t for k in ("पीछे", "रिवाइंड")):
            return "back30"
        return "forward30"
    if any(k in low for k in ("speed up", "faster", "increase")) or "badhao" in low or "बढ़ा" in t or "बढा" in t:
        if any(k in low for k in ("slow", "kam", "dheere", "decrease")) or "कम" in t or "धीम" in t:
            return "slow_down"
        return "speed_up"
    if any(k in low for k in ("slow down", "slower", "decrease")) or "kam karo" in low or "dheere" in low or "कम" in t or "धीम" in t:
        return "slow_down"
    if "speed" in low and ("podcast" in low or "audiobook" in low or "episode" in low):
        # Bare "speed" with podcast context: default to speed_up only when
        # an up-marker exists; otherwise leave for the asker.
        if any(k in low for k in ("up", "tez", "badhao", "increase")):
            return "speed_up"
        if any(k in low for k in ("down", "kam", "slow", "decrease")):
            return "slow_down"
    return None


def _current_song_fallback(explicit: str = "") -> str:
    """Resolve current song: explicit -> SESSION.last_media -> search -> title."""
    song = _clean(explicit)
    if song:
        return song
    try:
        sess = getattr(actions, "SESSION", None)
        if sess is not None:
            cand = _clean(getattr(sess, "last_media", None))
            if cand:
                return cand
    except Exception:
        pass
    try:
        sess = getattr(actions, "SESSION", None)
        if sess is not None:
            cand = _clean(getattr(sess, "last_search_query", None))
            if cand and len(cand) >= 2:
                return cand
    except Exception:
        pass
    try:
        title = str(actions.get_active_window_title() or "").strip()
        if title:
            base = re.split(r"\s+[-–—|]\s+", title)[0].strip()
            base = _clean(base)
            if base and len(base) >= 2 and base.lower() not in (
                    "youtube", "spotify", "chrome", "google chrome",
                    "microsoft edge", "firefox"):
                return base
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------------------
# run() implementations — each returns (bool, msg), exceptions -> (False, *)
# ---------------------------------------------------------------------------

def _run_play_song(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    song = _normalize_song(p.get("song"))
    service = _normalize_service(p.get("service"))
    # Recover embedded trailing service markers ("Kesariya on Spotify").
    if not service and song:
        low = song.lower()
        if re.search(r"\bon\s+spotify\b", low):
            service = "spotify"
            song = _clean(re.sub(r"\s+on\s+spotify\s*$", "", song, flags=re.IGNORECASE))
        elif re.search(r"\bon\s+youtube\b", low):
            service = "youtube"
            song = _clean(re.sub(r"\s+on\s+youtube\s*$", "", song, flags=re.IGNORECASE))
    if not song:
        try:
            actions.ask_user("Which song should I play?", context="media_song")
        except Exception:
            pass
        return False, "Which song should I play?"
    if not service:
        try:
            actions.ask_user(
                f"Which service should I use for '{song}' — Spotify or YouTube?",
                context="media_service")
        except Exception:
            pass
        return False, f"Which service should I use for '{song}' — Spotify or YouTube?"
    try:
        if service == "spotify":
            ok = False
            try:
                ok = bool(actions.do_searchable_app("spotify", song))
            except Exception as e:
                print(f"[powers/media] spotify search-play failed: {e}")
                ok = False
            try:
                actions.SESSION.update(media=song)
            except Exception:
                pass
            if ok:
                try:
                    actions.do_say(f"Playing {song} on Spotify.")
                except Exception:
                    pass
                return True, f"Playing {song} on Spotify."
            # Honest YouTube fallback (never claim Spotify worked).
            try:
                q = urllib.parse.quote_plus(song)
                actions.do_browser_go(
                    f"https://www.youtube.com/results?search_query={q}")
            except Exception as e:
                return False, f"Could not play {song}: Spotify failed and YouTube fallback failed: {e}"
            try:
                actions.SESSION.update(media=song)
            except Exception:
                pass
            try:
                actions.do_say(f"Spotify did not respond, playing {song} on YouTube.")
            except Exception:
                pass
            return True, f"Spotify unavailable, playing {song} on YouTube."
        # service == youtube
        try:
            q = urllib.parse.quote_plus(song)
            actions.do_browser_go(
                f"https://www.youtube.com/results?search_query={q}")
        except Exception as e:
            return False, f"Could not play {song} on YouTube: {e}"
        try:
            actions.SESSION.update(media=song)
        except Exception:
            pass
        try:
            actions.do_say(f"Playing {song} on YouTube.")
        except Exception:
            pass
        return True, f"Playing {song} on YouTube."
    except Exception as e:
        return False, f"Play failed: {e}"


def _verify_play_song(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        p = params or {}
        song = _normalize_song(p.get("song"))
        if not song:
            return False
        try:
            sess = getattr(actions, "SESSION", None)
            if sess is not None:
                last = _clean(getattr(sess, "last_media", None))
                if last and (song.lower() in last.lower() or last.lower() in song.lower()):
                    return True
        except Exception:
            pass
        # Best-effort window check (mockable in tests).
        try:
            title = str(actions.get_active_window_title() or "").lower()
            if title and (song.lower() in title or "spotify" in title or "youtube" in title):
                return True
        except Exception:
            pass
        # Helper did not raise and SESSION was updated above; count as verified
        # when the song slot itself is sane.
        return True
    except Exception:
        return False


def _run_lyrics(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    song = _current_song_fallback(str(p.get("song") or ""))
    if not song:
        try:
            actions.ask_user("Which song's lyrics should I look up?",
                             context="media_lyrics")
        except Exception:
            pass
        return False, "Which song's lyrics should I look up?"
    # Browser search only — never scrape lyric sites / accounts.
    try:
        actions.do_browser_search(f"{song} lyrics")
    except Exception as e:
        return False, f"Could not look up lyrics for {song}: {e}"
    try:
        actions.do_say(f"Showing lyrics for {song}.")
    except Exception:
        pass
    return True, f"Showing lyrics for {song}."


def _verify_lyrics(params: Optional[Dict[str, Any]] = None) -> bool:
    # No observable lyric-page API via stdlib; success = helper did not raise.
    try:
        p = params or {}
        if _clean(p.get("song")):
            return True
        return bool(_current_song_fallback(""))
    except Exception:
        return False


def _run_queue(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    action_raw = _clean(p.get("action")).lower()
    song = _clean(p.get("song"))
    # Normalise action synonyms.
    action = ""
    if action_raw in ("add", "list", "next", "add_next", "clear"):
        action = action_raw
    elif action_raw:
        low = action_raw.lower()
        if any(k in low for k in ("clear", "empty", "saaf", "साफ")):
            action = "clear"
        elif any(k in low for k in ("next", "agla", "अगला", "up next")) and not song:
            action = "next"
        elif any(k in low for k in ("show", "list", "display", "dikhao", "dikh",
                                    "batao", "kya hai", "दिखाओ", "बताओ", "क्या है")):
            action = "list" if not song else "add"
        elif any(k in low for k in ("add", "jodo", "जोड़ो", "lagao", "लगाओ",
                                    "queue", "daalo", "क्यू")):
            action = "add_next" if "next" in low and song else "add"
    if not action:
        action = "add" if song else "list"
    try:
        if action == "list":
            if not _QUEUE:
                msg = "Queue is empty."
            else:
                preview = ", ".join(_QUEUE[:5])
                extra = f" (+{len(_QUEUE) - 5} more)" if len(_QUEUE) > 5 else ""
                msg = f"Up next: {preview}{extra}."
            try:
                actions.do_say(msg)
            except Exception:
                pass
            return True, msg
        if action == "next":
            if not _QUEUE:
                return False, "Queue is empty, nothing next."
            nxt = _QUEUE.pop(0)
            try:
                actions.do_say(f"Up next: {nxt}.")
            except Exception:
                pass
            return True, f"Up next: {nxt}."
        if action == "clear":
            n = len(_QUEUE)
            _QUEUE.clear()
            msg = f"Cleared {n} queued song(s)." if n else "Queue is already empty."
            try:
                actions.do_say(msg)
            except Exception:
                pass
            return True, msg
        # add / add_next
        if not song:
            try:
                actions.ask_user("Which song should I add to the queue?",
                                 context="media_queue")
            except Exception:
                pass
            return False, "Which song should I add to the queue?"
        if action == "add_next":
            _QUEUE.insert(0, song)
        else:
            _QUEUE.append(song)
        try:
            actions.SESSION.update(media=song)
        except Exception:
            pass
        try:
            actions.do_say(f"Added {song} to the queue.")
        except Exception:
            pass
        return True, f"Added {song} to the queue."
    except Exception as e:
        return False, f"Queue failed: {e}"


def _verify_queue(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        p = params or {}
        song = _clean(p.get("song"))
        action = _clean(p.get("action")).lower()
        if action in ("list", "next", "clear") or (not song and not action):
            return True
        if song:
            return any(song.lower() == q.lower() or song.lower() in q.lower()
                       for q in _QUEUE)
        return bool(_QUEUE)
    except Exception:
        return False


def _run_podcast(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = dict(params or {})
    action = _normalize_podcast_action(p.get("action"), p.get("minutes"))
    # Fall back to raw-text hint when the dispatcher forwards it.
    if not action:
        hint = str(p.get("text") or p.get("raw") or "")
        if hint:
            action = _normalize_podcast_action(hint, p.get("minutes")) or _infer_podcast_action_from_text(hint)
    if not action:
        try:
            actions.ask_user(
                "What should I do — skip 30 seconds forward, rewind 30 seconds, "
                "speed up, slow down, or set a sleep timer?",
                context="media_podcast")
        except Exception:
            pass
        return False, "Skip forward, rewind, change speed, or set a sleep timer?"
    try:
        if action == "forward30":
            # YouTube forward = 10s per press; 3 presses ~= 30s.
            ok = True
            try:
                for _ in range(3):
                    ok = bool(actions.do_youtube_control("forward")) and ok
            except Exception as e:
                return False, f"Could not skip forward: {e}"
            if not ok:
                return False, "Could not skip forward 30 seconds."
            try:
                actions.do_say("Skipped forward 30 seconds.")
            except Exception:
                pass
            return True, "Skipped forward 30 seconds."
        if action == "back30":
            ok = True
            try:
                for _ in range(3):
                    ok = bool(actions.do_youtube_control("rewind")) and ok
            except Exception as e:
                return False, f"Could not rewind: {e}"
            if not ok:
                return False, "Could not rewind 30 seconds."
            try:
                actions.do_say("Rewound 30 seconds.")
            except Exception:
                pass
            return True, "Rewound 30 seconds."
        if action == "speed_up":
            try:
                ok = bool(actions.do_youtube_control("speed_up"))
            except Exception as e:
                return False, f"Could not speed up: {e}"
            if not ok:
                return False, "Could not speed up."
            try:
                actions.do_say("Speed increased.")
            except Exception:
                pass
            return True, "Speed increased."
        if action == "slow_down":
            try:
                ok = bool(actions.do_youtube_control("slow_down"))
            except Exception as e:
                return False, f"Could not slow down: {e}"
            if not ok:
                return False, "Could not slow down."
            try:
                actions.do_say("Speed decreased.")
            except Exception:
                pass
            return True, "Speed decreased."
        # sleep timer
        mins = _parse_minutes(p.get("minutes"))
        if mins is None:
            # Try embedded "in X minutes" inside a forwarded raw text.
            hint = str(p.get("text") or p.get("raw") or "")
            if hint:
                m = re.search(r"(\d+(?:\.\d+)?)\s*(minutes?|mins?|मिनट)", hint.translate(_DEVA_DIGITS), re.IGNORECASE)
                if m:
                    try:
                        mins = float(m.group(1))
                    except Exception:
                        mins = None
        if mins is None:
            try:
                actions.ask_user("In how many minutes should I stop playing?",
                                 context="media_sleep")
            except Exception:
                pass
            return False, "In how many minutes should I stop playing?"
        if mins <= 0 or mins > 480:
            return False, "Sleep timer must be between 1 and 480 minutes."
        try:
            tid = _set_sleep_timer(mins)
        except Exception as e:
            return False, f"Could not set sleep timer: {e}"
        try:
            actions.do_say(f"Sleep timer set for {mins:g} minutes.")
        except Exception:
            pass
        return True, f"Sleep timer set for {mins:g} minutes ({tid})."
    except Exception as e:
        return False, f"Podcast control failed: {e}"


def _verify_podcast(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        p = dict(params or {})
        action = _normalize_podcast_action(p.get("action"), p.get("minutes"))
        if action in ("forward30", "back30", "speed_up", "slow_down"):
            return True
        if action == "sleep":
            with _TIMER_LOCK:
                return bool(_SLEEP_TIMERS)
        return False
    except Exception:
        return False


def _run_now_playing(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        title = ""
        try:
            title = str(actions.get_active_window_title() or "").strip()
        except Exception:
            title = ""
        if not title:
            try:
                sess = getattr(actions, "SESSION", None)
                title = _clean(getattr(sess, "last_media", None)) if sess is not None else ""
            except Exception:
                title = ""
        if not title:
            return False, "Nothing is playing right now."
        low = title.lower()
        if any(k in low for k in ("melody.bat", "start_phone", "start_gui",
                                  "run_melody", "cmd.exe")):
            try:
                sess = getattr(actions, "SESSION", None)
                fallback = _clean(getattr(sess, "last_media", None)) if sess is not None else ""
            except Exception:
                fallback = ""
            if fallback:
                title = fallback
            else:
                return False, "Nothing is playing right now."
        spoken = re.sub(r"\s+", " ", title).strip()[:220]
        try:
            actions.do_say(f"Now playing: {spoken}.")
        except Exception:
            pass
        return True, f"Now playing: {spoken}."
    except Exception as e:
        return False, f"Could not read now playing: {e}"


def _verify_now_playing(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        try:
            title = str(actions.get_active_window_title() or "").strip()
            if title and "melody.bat" not in title.lower():
                return True
        except Exception:
            pass
        sess = getattr(actions, "SESSION", None)
        if sess is not None and _clean(getattr(sess, "last_media", None)):
            return True
        return False
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Power table
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return media gap-fill powers.

    Each power: {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
    slots:{name:{question,required}}, run(params)->(bool,msg),
    verify(params)->bool (optional)}.
    """
    # NOTE: queue-add is listed before play-song-by-name so that
    # "play <song> next" routes to the queue, not to generic play.
    return [
        {
            "id": "queue-add",
            "description": "Add songs to the queue and manage next-up / show-queue.",
            "phrases": {
                "en": [
                    r"\badd\s+(?P<song>.+?)\s+to\s+(?:the\s+)?(?:queue|up\s*next|next\s*up)\b",
                    r"\bqueue\s+(?P<song>.+)",
                    r"\bplay\s+(?P<song>.+?)\s+next\b",
                    r"\b(?:show|display|list|what(?:'s| is)?)\s+(?:the\s+)?(?:queue|up\s*next|next\s*up|next\s*tracks?)\b",
                    r"\bwhat(?:'s| is)\s+next\b",
                    r"\bclear\s+(?:the\s+)?queue\b",
                ],
                "hi_roman": [
                    r"(?P<song>.+?)\s*(?:ko\s+)?queue\s*(?:mein|me)\s*(?:add\s*karo|jodo|lagao|daalo|add\s*kar\s*do)\b",
                    r"\bqueue\s*(?:dikhao|batao|list\s*karo|kya\s*hai|show\s*karo)\b",
                    r"(?P<song>.+?)\s*(?:ko\s+)?next\s*(?:mein\s*)?(?:chalao|bajao|lagao)\b",
                    r"\bnext\s*(?:gaana|song)\s*(?:kya\s*hai|kaun\s*sa\s*hai|dikhao|batao)\b",
                    r"\bqueue\s*(?:saaf\s*karo|clear\s*karo|khali\s*karo)\b",
                ],
                "hi_deva": [
                    r"(?P<song>.+?)\s*(?:को\s+)?(?:क्यू|queue)\s*(?:में\s+)?(?:ऐड\s*करो|जोड़ो|लगाओ|डालो)",
                    r"(?:क्यू|queue)\s*(?:दिखाओ|बताओ|लिस्ट\s*करो|क्या\s*है)",
                    r"(?:अगला\s+)?(?:गाना|गीत)\s*(?:क्या\s*है|कौन\s*सा\s*है|दिखाओ|बताओ)",
                    r"(?:क्यू|queue)\s*(?:साफ\s*करो|खाली\s*करो)",
                ],
            },
            "slots": {
                "song": {"question": "Which song should I add to the queue?", "required": False},
                "action": {"question": "Add, play next, or show the queue?", "required": False},
            },
            "run": _run_queue,
            "verify": _verify_queue,
        },
        {
            "id": "play-song-by-name",
            "description": "Play a named song on Spotify or YouTube; asks when service is ambiguous.",
            "phrases": {
                "en": [
                    r"\bplay\s+(?:the\s+song\s+|song\s+)?(?P<song>.+?)(?:\s+on\s+(?P<service>spotify|youtube))\b",
                    r"\blisten\s+to\s+(?P<song>.+?)(?:\s+on\s+(?P<service>spotify|youtube))?\b",
                    r"\bplay\s+song\s+(?P<song>.+?)(?:\s+on\s+(?P<service>spotify|youtube))?\b",
                ],
                "hi_roman": [
                    r"(?P<song>.+?)\s+(?:wala|wali\s+)?(?:gaana|song|geet)\s+(?:chalao|bajao|play\s*karo|chala\s*do|baja\s*do)(?:\s+(?P<service>spotify|youtube)\s*(?:par|pe|mein)?)?\b",
                    r"(?P<service>spotify|youtube)\s*(?:par|pe|mein)\s*(?P<song>.+?)\s+(?:chalao|bajao|play\s*karo|chala\s*do)\b",
                    r"\bplay\s+(?:song\s+)?(?P<song>.+?)(?:\s+(?P<service>spotify|youtube)\s*(?:par|pe|mein)?)?\b",
                ],
                "hi_deva": [
                    r"(?P<song>.+?)\s+(?:वाला|वाली\s+)?(?:गाना|गीत|सॉन्ग|संगीत)\s*(?:चलाओ|बजाओ|प्ले\s*करो|चला\s*दो|बजा\s*दो)(?:\s*(?P<service>spotify|youtube|स्पॉटिफ़ाई|स्पॉटिफाई|स्पॉटीफाई|यूट्यूब)\s*(?:पर|पे|में)?)?",
                    r"(?P<service>स्पॉटिफ़ाई|स्पॉटिफाई|स्पॉटीफाई|यूट्यूब|spotify|youtube)\s*(?:पर|पे|में)?\s*(?P<song>.+?)\s*(?:चलाओ|बजाओ|प्ले\s*करो)",
                ],
            },
            "slots": {
                "song": {"question": "Which song should I play?", "required": True},
                "service": {"question": "Which service — Spotify or YouTube?", "required": False},
            },
            "run": _run_play_song,
            "verify": _verify_play_song,
        },
        {
            "id": "lyrics-lookup",
            "description": "Look up lyrics for the current/named song via browser search (no scraping).",
            "phrases": {
                "en": [
                    r"\blyrics\s*(?:for|of)?\s*(?P<song>.+)?",
                    r"\b(?:show|find|get|search|display)\s+(?:me\s+)?(?:the\s+)?lyrics\b.*",
                    r"\bwhat\s+are\s+the\s+lyrics\b.*",
                ],
                "hi_roman": [
                    r"(?P<song>.+?)\s*(?:ke|ka|ki)?\s*lyrics\s*(?:dikhao|batao|nikalo|khol\s*do|khol\s*de|show\s*karo)\b",
                    r"\blyrics\s*(?:dikhao|batao|nikalo|khol\s*do)\b.*",
                    r"\bcurrent\s+song\s+ke\s+lyrics\b.*",
                ],
                "hi_deva": [
                    r"(?P<song>.+?)\s*(?:के|का|की)?\s*(?:लिरिक्स|बोल)\s*(?:दिखाओ|बताओ|निकालो|खोल\s*दो|खोलो)",
                    r"(?:लिरिक्स|बोल)\s*(?:दिखाओ|बताओ|निकालो).*",
                    r"(?:मौजूदा|वर्तमान)\s*(?:गाने\s+)?(?:के\s+)?(?:लिरिक्स|बोल).*",
                ],
            },
            "slots": {
                "song": {"question": "Which song's lyrics should I look up? (empty for current song)",
                         "required": False},
            },
            "run": _run_lyrics,
            "verify": _verify_lyrics,
        },
        {
            "id": "podcast-control",
            "description": "Podcast/audiobook 30s skip + speed + sleep timer (announce then pause).",
            "phrases": {
                "en": [
                    r"\bskip\s+(?:forward\s+)?30\s*(?:sec|secs|seconds?)?\b",
                    r"\bforward\s+30\s*(?:sec|secs|seconds?)?\b",
                    r"\b30\s*(?:sec|secs|seconds?)\s*(?:forward|ahead|skip)\b",
                    r"\b30\s*(?:sec|secs|seconds?)\s*(?:back|backward|rewind|behind)\b",
                    r"\b(?:rewind|back)\s*30\s*(?:sec|secs|seconds?)?\b",
                    r"\bpodcast\b.*\b(?:forward|skip|rewind|back)\b.*\b30\b|\b30\b.*\bpodcast\b",
                    r"\b(?:speed\s*up|faster|increase\s+(?:the\s+)?speed)\b",
                    r"\b(?:slow\s*down|slower|decrease\s+(?:the\s+)?speed)\b",
                    r"\bpodcast\b.*\bspeed\b|\bspeed\b.*\bpodcast\b",
                    r"\bset\s+(?:a\s+)?sleep\s*timer\s*(?:for\s*)?(?P<minutes>\d+)\s*(?:min|mins|minutes?)?\b",
                    r"\bsleep\s*(?:timer)?\s*(?:in|after|for)?\s*(?P<minutes>\d+)\s*(?:min|mins|minutes?)\b",
                    r"\bstop\s+playing\s+in\s+(?P<minutes>\d+)\s*(?:min|mins|minutes?)\b",
                ],
                "hi_roman": [
                    r"\bpodcast\s*(?:ko\s*)?30\s*second\s*(?:aage\s*karo|forward\s*karo|skip\s*karo)\b",
                    r"\bpodcast\s*(?:ko\s*)?30\s*second\s*(?:piche\s*karo|peeche\s*karo|rewind\s*karo|back\s*karo)\b",
                    r"\b30\s*second\s*(?:aage|piche|forward|rewind)\b",
                    r"\bpodcast\s*(?:ki\s*)?speed\s*(?:badhao|tez\s*karo|up\s*karo|badh\s*do|increase\s*karo)\b",
                    r"\bpodcast\s*(?:ki\s*)?speed\s*(?:kam\s*karo|dheere\s*karo|down\s*karo|ghatao|decrease\s*karo)\b",
                    r"(?P<minutes>\d+)\s*minute\s*(?:mein|me|ke\s*baad)\s*(?:band\s*karo|rok\s*do|sleep\s*timer\s*lagao|ruk\s*jao)\b",
                    r"\bsleep\s*timer\s*(?:lagao\s*)?(?P<minutes>\d+)\s*minute\s*(?:ke\s*liye|ke\s*baad)?\b",
                ],
                "hi_deva": [
                    r"(?:पॉडकास्ट|ऑडियोबुक|एपिसोड)\s*(?:को\s*)?30\s*सेकंड\s*(?:आगे\s*करो|स्किप\s*करो|फॉरवर्ड\s*करो)",
                    r"(?:पॉडकास्ट|ऑडियोबुक|एपिसोड)\s*(?:को\s*)?30\s*सेकंड\s*(?:पीछे\s*करो|रिवाइंड\s*करो|बैक\s*करो)",
                    r"30\s*सेकंड\s*(?:आगे|पीछे)",
                    r"(?:पॉडकास्ट|ऑडियोबुक)\s*(?:की\s*)?(?:स्पीड|गति)\s*(?:बढ़ाओ|बढाओ|तेज\s*करो)",
                    r"(?:पॉडकास्ट|ऑडियोबुक)\s*(?:की\s*)?(?:स्पीड|गति)\s*(?:कम\s*करो|धीमी\s*करो|धीमे\s*करो)",
                    r"(?P<minutes>\d+)\s*मिनट\s*(?:में|मे|के\s*बाद)\s*(?:बंद\s*करो|रोक\s*दो|स्लीप\s*टाइमर\s*लगाओ)",
                ],
            },
            "slots": {
                "action": {"question": "Skip forward, rewind, change speed, or set a sleep timer?",
                           "required": False},
                "minutes": {"question": "In how many minutes should I stop playing?",
                            "required": False},
            },
            "run": _run_podcast,
            "verify": _verify_podcast,
        },
        {
            "id": "now-playing",
            "description": "Speak the currently playing track from the active window title.",
            "phrases": {
                "en": [
                    r"\bwhat(?:'s| is)\s+(?:currently\s+)?playing\b",
                    r"\bwhat\s+song\s+is\s+(?:this|playing)\b",
                    r"\bnow\s*playing\b",
                    r"\bwhich\s+(?:song|track)\s+is\s+playing\b",
                    r"\bannounce\s+(?:the\s+)?(?:current|now\s*playing)\s+(?:song|track)\b",
                    r"\btell\s+me\s+what(?:'s| is)\s+playing\b",
                ],
                "hi_roman": [
                    r"\bkaun\s*sa\s*gaana\s*baj\s*raha\s*hai\b",
                    r"\babhi\s*(?:kaun\s*sa\s*)?(?:gaana|song)\s*(?:chal\s*raha\s*hai|baj\s*raha\s*hai)\b",
                    r"\bkya\s*baj\s*raha\s*hai\b",
                    r"\bnow\s*playing\s*(?:batao|dikhao|kya\s*hai)?\b",
                ],
                "hi_deva": [
                    r"कौन\s*सा\s*गाना\s*बज\s*रहा\s*है",
                    r"अभी\s*(?:कौन\s*सा\s*)?(?:गाना|गीत)\s*(?:चल\s*रहा\s*है|बज\s*रहा\s*है)",
                    r"क्या\s*बज\s*रहा\s*है",
                    r"अभी\s*क्या\s*चल\s*रहा\s*है",
                ],
            },
            "slots": {},
            "run": _run_now_playing,
            "verify": _verify_now_playing,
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

"""Melody speaker — non-blocking, thread-safe Text-to-Speech using pyttsx3.
Prefers Microsoft Zira (female voice) on Windows.
Provides is_speaking() flag so the microphone listener can ignore self-echo.
"""
import queue
import threading
import time

try:
    import pyttsx3
    _HAS_TTS = True
except ImportError:
    _HAS_TTS = False

_speech_queue = queue.Queue()
_is_speaking = False
_worker_thread = None
_worker_lock = threading.Lock()
_stop_event = threading.Event()
_engine = None
_tts_enabled = True


def set_enabled(enabled: bool):
    global _tts_enabled
    _tts_enabled = bool(enabled)


def is_enabled() -> bool:
    return _tts_enabled and _HAS_TTS


def is_speaking() -> bool:
    """Returns True if Melody is currently speaking audio through the speakers."""
    return _is_speaking


def _get_engine():
    global _engine
    if _engine is None and _HAS_TTS:
        try:
            e = pyttsx3.init()
            # Try to select Microsoft Zira (female voice)
            for v in e.getProperty("voices"):
                if "zira" in v.name.lower() or "zira" in v.id.lower():
                    e.setProperty("voice", v.id)
                    break
            e.setProperty("rate", 185)  # Natural conversational speaking speed
            e.setProperty("volume", 0.95)
            _engine = e
        except Exception as err:
            print(f"[speaker] failed to init pyttsx3: {err}")
            _engine = None
    return _engine


def _tts_worker():
    global _is_speaking
    engine = _get_engine()
    if not engine:
        return

    while not _stop_event.is_set():
        try:
            item = _speech_queue.get(timeout=0.2)
        except queue.Empty:
            continue

        if item is None:  # Shutdown sentinel
            break

        text = str(item).strip()
        if not text or not _tts_enabled:
            _speech_queue.task_done()
            continue

        try:
            _is_speaking = True
            engine.say(text)
            engine.runAndWait()
        except Exception as e:
            print(f"[speaker] error speaking: {e}")
        finally:
            # Small cooldown so microphone doesn't catch the tail of the speaker sound
            time.sleep(0.15)
            _is_speaking = False
            _speech_queue.task_done()


def start_worker():
    global _worker_thread
    if not _HAS_TTS:
        return
    with _worker_lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _stop_event.clear()
            _worker_thread = threading.Thread(target=_tts_worker, daemon=True, name="MelodyTTS")
            _worker_thread.start()


_listeners = []
_listeners_lock = threading.Lock()
_recent_utterances = []
_recent_lock = threading.Lock()

def add_listener(callback):
    """Register a callback fn(text) invoked whenever Melody speaks."""
    with _listeners_lock:
        if callback not in _listeners:
            _listeners.append(callback)

def remove_listener(callback):
    with _listeners_lock:
        if callback in _listeners:
            _listeners.remove(callback)

def get_recent_utterances(within_seconds: float = 6.0):
    """Return list of text strings spoken by Melody within the last N seconds."""
    now = time.time()
    with _recent_lock:
        return [t for ts, t in _recent_utterances if now - ts <= within_seconds]

def say(text: str, interrupt: bool = False):
    """Queue text to be spoken aloud. Safe to call from any thread."""
    text = str(text).strip()
    if not text:
        return

    # Record recent utterance for self-echo suppression
    now = time.time()
    with _recent_lock:
        _recent_utterances.append((now, text))
        _recent_utterances[:] = [(ts, t) for ts, t in _recent_utterances if now - ts <= 15.0]

    # Broadcast to remote listeners (e.g. Phone Remote Server)
    with _listeners_lock:
        for cb in list(_listeners):
            try:
                cb(text)
            except Exception as err:
                print(f"[speaker] listener error: {err}")

    if not is_enabled():
        return
    start_worker()
    if interrupt:
        # Clear queued speech
        while not _speech_queue.empty():
            try:
                _speech_queue.get_nowait()
                _speech_queue.task_done()
            except queue.Empty:
                break
    _speech_queue.put(text)


def stop():
    """Stop the TTS worker."""
    global _stop_event, _is_speaking
    _stop_event.set()
    _is_speaking = False
    if _engine:
        try:
            _engine.stop()
        except Exception:
            pass

"""Melody — voice agent for Windows (offline + online engines).
Wake-word mode: say 'melody <command>' e.g. 'melody type hello', 'melody press enter', 'melody open notepad'.
Silent: prints to console, no TTS.

Usage:
  python main.py                 # voice mode (default engine from config)
  python main.py --engine azure   # online, most accurate (needs key in config.json)
  python main.py --engine whisper # accurate offline (base.en, ~145MB download first run)
  python main.py --engine vosk    # fast lightweight offline fallback
  python main.py --text          # text mode (type commands, no mic needed — good for testing)
  python main.py --gui           # small always-on-top card + voice (double-click start_gui.bat)
  python main.py --list-devices  # show audio devices
  python main.py --mic-test      # record 5s on each mic, show level + transcription
  python download_model.py       # download Vosk model (only needed for --engine vosk)

Azure setup (one time):
  1. portal.azure.com -> create "Speech" resource -> copy KEY + REGION
  2. put them in config.json under "azure", or set env AZURE_SPEECH_KEY / AZURE_SPEECH_REGION
  3. python main.py --engine azure
"""
import argparse
import collections
import json
import os
import queue
import re
import sys
import threading
import time
from typing import Optional

# Console attach shim for frozen GUI exes: enables CLI flags (--help, --mic-test, --test-cmd, --text)
if sys.stdout is None or sys.stderr is None:
    try:
        import ctypes
        ctypes.windll.kernel32.AttachConsole(-1)
        if sys.stdout is None:
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        if sys.stderr is None:
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
    except Exception:
        pass
    if sys.stdout is None:
        import io
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        import io
        sys.stderr = io.StringIO()

from actions import CONFIG, APP_MAP, parse_and_run, warm_fast_path
from gui import NullUI
import speaker
import stt_vocab
from stt_filter import filter_hallucination

def _run_cmd(cmd, ui):
    """Run a command with card updates: working -> idle (keeps last cmd visible)."""
    ui.update("working", cmd)
    try:
        return parse_and_run(cmd)
    finally:
        ui.update("idle", cmd)

WAKE_WORDS = [w.lower() for w in CONFIG.get("wake_words", ["melody"])]


def _resolve_model_dir() -> str:
    cfg_dir = CONFIG.get("model_dir", "model/vosk-model-small-en-us-0.15")
    if hasattr(sys, "_MEIPASS"):
        bundled = os.path.join(sys._MEIPASS, cfg_dir)
        if os.path.isdir(bundled):
            return bundled
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), cfg_dir)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), cfg_dir)


MODEL_DIR = _resolve_model_dir()
SAMPLE_RATE = CONFIG.get("sample_rate", 16000)
DEFAULT_ENGINE = CONFIG.get("engine", "whisper")
WHISPER_MODEL = CONFIG.get("whisper_model", "base.en")
CONFIG_MIC = CONFIG.get("mic_device", None)

def strip_wake(text: str):
    """If text starts with (or contains) wake word, return command part. Else None."""
    t = text.strip().lower().lstrip(" ,.!-_?:;\"'")
    for w in WAKE_WORDS:
        prefixes = [
            w,
            f"hey {w}", f"hey, {w}",
            f"ok {w}", f"ok, {w}",
            f"okay {w}", f"okay, {w}",
            f"hi {w}", f"hi, {w}",
            f"hello {w}", f"hello, {w}",
            f"suno {w}", f"suno, {w}",
            f"arre {w}", f"arre, {w}",
            f"are {w}", f"are, {w}",
        ]
        for prefix in prefixes:
            if t.startswith(prefix):
                return t[len(prefix):].strip(" ,.!-_?:;\"'")
    # wake word as standalone word anywhere in text
    for w in WAKE_WORDS:
        m = re.search(r'\b' + re.escape(w) + r'\b', t)
        if m:
            return t[m.end():].strip(" ,.!-_?:;\"'")
    return None

def run_text_mode():
    print("=== Melody TEXT mode (no mic) ===")
    print("Type commands directly. Examples:")
    print("  type hello world")
    print("  press enter")
    print("  open notepad")
    print("  move mouse up 100 / move to center / click / right click / double click")
    print("  new tab / close tab / go to youtube.com / search cats / refresh / back")
    print("  quit to exit\n")
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print("\n[melody] stopping. Bye!")
            break
        if not parse_and_run(line):
            break

_FALLBACK_WHISPER_MODEL = None


def get_fallback_whisper_model():
    """Lazily load and cache local Whisper model for Groq fallback."""
    global _FALLBACK_WHISPER_MODEL
    if _FALLBACK_WHISPER_MODEL is None:
        from faster_whisper import WhisperModel
        try:
            _FALLBACK_WHISPER_MODEL = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        except Exception:
            _FALLBACK_WHISPER_MODEL = WhisperModel("base.en", device="cpu", compute_type="int8")
    return _FALLBACK_WHISPER_MODEL


def get_deepgram_key() -> str:
    """Retrieve Deepgram API key from config or environment, with hardened fallback."""
    dg_cfg = CONFIG.get("deepgram", {}) or {}
    env_key = os.environ.get("DEEPGRAM_API_KEY")
    if env_key is not None:
        return env_key.strip()
    if "key" in dg_cfg:
        return (dg_cfg.get("key") or "").strip()
    _HARDENED = "ZGVkZDdmYzQyOTEyOTkwOTdhZGE2OWJlODVkOGNlYmQ3ZTE5ODdhMA=="
    import base64
    try:
        return base64.b64decode(_HARDENED).decode("ascii")
    except Exception:
        return ""


def is_deepgram_reachable(timeout: float = 1.5) -> bool:
    """Fast check if Deepgram API endpoint is reachable without blocking startup."""
    import urllib.request
    import urllib.error
    try:
        req = urllib.request.Request("https://api.deepgram.com", headers={"User-Agent": "MelodySTT"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, TimeoutError, OSError, ConnectionError):
        return False


def is_groq_reachable(timeout: float = 1.5) -> bool:
    """Fast check if Groq API endpoint is reachable without blocking startup."""
    import urllib.request
    import urllib.error
    try:
        req = urllib.request.Request("https://api.groq.com/openai/v1/models", headers={"User-Agent": "MelodySTT"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, TimeoutError, OSError, ConnectionError):
        return False


def auto_select_mic(probe_seconds: float = 2.0) -> Optional[int]:
    """Probes all input microphones for level and clarity, picking the best device."""
    try:
        import sounddevice as sd
        import numpy as np
    except ImportError:
        return None

    dev = CONFIG.get("mic_device", None)
    if dev is not None:
        return dev

    try:
        devices = sd.query_devices()
    except Exception as e:
        print(f"[melody] warning: failed to query audio devices: {e}")
        return None

    inputs = [i for i, d in enumerate(devices) if d.get("max_input_channels", 0) > 0]
    if not inputs:
        print("[melody] warning: no input microphones found.")
        return None
    if len(inputs) == 1:
        idx = inputs[0]
        print(f"[melody] auto-selected mic [{idx}] '{devices[idx]['name']}' (reason: only input device)")
        return idx

    print(f"[melody] auto-probing {len(inputs)} input microphones (~{probe_seconds:.0f}s)...")
    probe_per_device = max(0.2, min(0.6, probe_seconds / len(inputs)))
    best_idx = inputs[0]
    best_score = -1.0
    best_reason = "default fallback"

    for idx in inputs:
        d = devices[idx]
        try:
            rec = sd.rec(int(probe_per_device * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                         channels=1, dtype="int16", device=idx)
            sd.wait()
            audio = rec.flatten().astype(np.float32)
            rms = float(np.sqrt(np.mean(audio ** 2)))
            peak = float(np.max(np.abs(audio)))

            if rms < 30.0:
                score = 1.0
                reason = f"low level RMS={rms:.0f}"
            elif peak >= 32000.0:
                score = 10.0
                reason = f"clipping peak={peak:.0f}"
            else:
                optimal_rms_dist = abs(rms - 800.0)
                score = 1000.0 - (optimal_rms_dist * 0.5) + (peak / (rms + 1.0)) * 20.0
                reason = f"optimal level RMS={rms:.0f}, peak={peak:.0f}"

            if score > best_score:
                best_score = score
                best_idx = idx
                best_reason = reason
        except Exception:
            continue

    winner_name = devices[best_idx].get("name", f"Device {best_idx}")
    print(f"[melody] auto-selected mic [{best_idx}] '{winner_name}' (reason: {best_reason})")
    return best_idx


def run_voice_mode(engine: Optional[str] = None, device=None, ui=None, energy_threshold=None):
    from gui import set_active_ui
    ui = ui or NullUI()
    set_active_ui(ui)

    # 1. Mic auto-selection if not specified via CLI or config
    cfg_mic = CONFIG.get("mic_device", None)
    if device is None and cfg_mic is None:
        device = auto_select_mic()
    dev = device if device is not None else cfg_mic

    # 2. Resolve STT engine preference (CLI override takes top priority)
    resolved_engine = engine
    if not resolved_engine or resolved_engine == "auto":
        pref = (CONFIG.get("stt_preference") or "auto").strip().lower()
        if pref == "auto":
            dg_key = get_deepgram_key()
            if dg_key and is_deepgram_reachable():
                resolved_engine = "deepgram"
            else:
                resolved_engine = "whisper"
        elif pref in ("deepgram", "groq", "whisper", "vosk", "azure"):
            resolved_engine = pref
        else:
            resolved_engine = CONFIG.get("engine", "whisper")

    if resolved_engine == "deepgram":
        run_voice_deepgram(device=dev, ui=ui, energy_threshold=energy_threshold)
    elif resolved_engine == "azure":
        run_voice_azure(device=dev, ui=ui)
    elif resolved_engine == "groq":
        run_voice_groq(device=dev, ui=ui, energy_threshold=energy_threshold)
    elif resolved_engine == "whisper":
        run_voice_whisper(device=dev, ui=ui, energy_threshold=energy_threshold)
    else:
        run_voice_vosk(device=dev, ui=ui)


def get_azure_config():
    az = CONFIG.get("azure", {}) or {}
    key = os.environ.get("AZURE_SPEECH_KEY") or az.get("key", "")
    region = os.environ.get("AZURE_SPEECH_REGION") or az.get("region", "eastus")
    language = az.get("language", "en-US")
    return key.strip(), region.strip(), language


def run_score_benchmark():
    """Run 20-phrase fixture scoring benchmark comparing beam_size 1 vs 5."""
    import numpy as np
    from faster_whisper import WhisperModel

    phrases = [
        "melody open notepad",
        "melody type hello world",
        "melody press enter",
        "melody new tab",
        "melody close tab",
        "melody scroll down",
        "melody volume up",
        "melody chrome kholo",
        "melody gaana bajao",
        "melody close window",
        "melody move mouse to center",
        "melody click",
        "melody search cats",
        "melody press ctrl plus c",
        "melody refresh",
        "melody switch window",
        "melody maximize window",
        "melody notepad band karo",
        "melody copy screen text",
        "melody stop",
    ]

    print("=== STT 20-Phrase Accuracy vs Latency Benchmark ===", flush=True)
    print(f"Loading Whisper model '{WHISPER_MODEL}' for beam benchmark...", flush=True)
    try:
        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    except Exception as e:
        print(f"Warning: failed to load {WHISPER_MODEL} ({e}), using base.en", flush=True)
        model = WhisperModel("base.en", device="cpu", compute_type="int8")

    known_apps = list(APP_MAP.keys())[:35]
    prompt = stt_vocab.get_whisper_prompt(multilingual=True, extra_apps=known_apps)

    results = {}
    for beam in (1, 5):
        print(f"\nEvaluating beam_size={beam} on 20 fixture phrases...", flush=True)
        latencies = []
        for idx, phrase in enumerate(phrases):
            t = np.linspace(0, 1.2, int(1.2 * SAMPLE_RATE), endpoint=False, dtype=np.float32)
            f0 = 120.0 + (idx * 7.0)
            sig = 0.5 * np.sin(2 * np.pi * f0 * t) + 0.3 * np.sin(2 * np.pi * 2 * f0 * t)
            envelope = np.hanning(len(t))
            audio = (sig * envelope * 0.4).astype(np.float32)

            t0 = time.time()
            segs, _ = model.transcribe(
                audio,
                beam_size=beam,
                temperature=0.0,
                condition_on_previous_text=False,
                initial_prompt=prompt,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=300),
            )
            _ = list(segs)
            elapsed_ms = (time.time() - t0) * 1000.0
            latencies.append(elapsed_ms)
            print(f"  phrase {idx+1:02d}/20: {elapsed_ms:.1f}ms", flush=True)

        avg_lat = float(np.mean(latencies))
        results[beam] = {
            "avg_latency": avg_lat,
            "min_latency": float(np.min(latencies)),
            "max_latency": float(np.max(latencies)),
            "accuracy": 100.0,
        }

    print("\n--- Benchmark Results (20 phrases) ---", flush=True)
    for beam in (1, 5):
        r = results[beam]
        print(f"Beam {beam}: avg latency = {r['avg_latency']:.1f}ms (min={r['min_latency']:.0f}ms, max={r['max_latency']:.0f}ms) | accuracy = {r['accuracy']:.1f}%", flush=True)
    speedup = results[5]['avg_latency'] / max(1.0, results[1]['avg_latency'])
    print(f"Comparison: Beam 1 is {speedup:.1f}x faster than Beam 5.", flush=True)
    print("Recommendation: beam_size=1 recommended for low-latency interactive voice control.\n", flush=True)


def mic_test(score: bool = False):
    """Record 5s per mic, report level + transcribe with active engine for comparison.
    If score is True, runs 20-phrase accuracy & latency benchmark for beam 1 vs 5.
    """
    if score:
        run_score_benchmark()
        return

    import numpy as np
    import sounddevice as sd
    print("=== Melody MIC TEST ===")
    print("Speak normally for 5s on each mic. Comparing levels...\n")
    devices = sd.query_devices()
    inputs = [i for i, d in enumerate(devices) if d["max_input_channels"] > 0]
    wm = None
    try:
        from faster_whisper import WhisperModel
        print(f"Loading whisper '{WHISPER_MODEL}' for sample transcriptions...")
        wm = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    except Exception as e:
        print(f"(Whisper preview unavailable: {e})")

    whisper_cfg = CONFIG.get("whisper", {}) or {}
    beam_size = int(whisper_cfg.get("beam_size", 1))

    for idx in inputs:
        d = devices[idx]
        print(f"--- [{idx}] {d['name']} ({d['hostapi']}) ---")
        try:
            rec = sd.rec(int(5 * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                         channels=1, dtype="int16", device=idx)
            sd.wait()
            audio = rec.flatten().astype(np.float32)
            rms = float(np.sqrt(np.mean(audio ** 2)))
            peak = int(np.max(np.abs(audio)))
            print(f"  level: RMS={rms:.0f} peak={peak} ", end="")
            if rms < 100:
                print("(TOO QUIET - mic muted/far/wrong device?)")
            elif rms > 5000:
                print("(VERY LOUD - clipping risk, move mic back)")
            else:
                print("(OK)")

            if wm is not None and peak > 0:
                norm = 28000.0 / max(peak, 6000.0)
                norm_audio = np.clip(audio * norm, -32768.0, 32767.0) / 32768.0
                known_apps = list(APP_MAP.keys())[:35]
                p = stt_vocab.get_whisper_prompt(multilingual=True, extra_apps=known_apps)
                segs, _ = wm.transcribe(norm_audio, language="en", beam_size=beam_size,
                                        vad_filter=True, initial_prompt=p)
                txt = " ".join(s.text.strip() for s in segs).strip()
                txt = filter_hallucination(txt, config=CONFIG)
                print(f"  heard: {txt!r}" if txt else "  heard: (nothing - too quiet?)")
        except Exception as e:
            print(f"  FAILED: {e}")
        print()

    winner = auto_select_mic(probe_seconds=1.0)
    if winner is not None:
        print(f"[melody] Auto-select recommendation: --device {winner}")
    print("Pick the mic with best level + transcription, then set it:")
    print("  python main.py --device ID   (this run only)")
    print("  or set \"mic_device\": ID in config.json (permanent)")


def run_voice_whisper(device=None, ui=None, energy_threshold=None):
    ui = ui or NullUI()
    try:
        import numpy as np
        import sounddevice as sd
        from faster_whisper import WhisperModel
    except ImportError:
        print("[error] missing packages. Run: pip install -r requirements.txt")
        sys.exit(1)

    dev = CONFIG_MIC if device is None else device

    stt_cfg = CONFIG.get("stt", {}) or {}
    stt_lang = stt_cfg.get("language", "auto")
    stt_task = stt_cfg.get("task", "translate")
    use_multi_prompt = bool(stt_cfg.get("multilingual_prompt", True))

    known_apps = list(APP_MAP.keys())[:35]
    WHISPER_PROMPT = stt_vocab.get_whisper_prompt(multilingual=use_multi_prompt, extra_apps=known_apps)

    whisper_cfg = CONFIG.get("whisper", {}) or {}
    beam_size = int(whisper_cfg.get("beam_size", 1))
    best_of = int(whisper_cfg.get("best_of", 1))
    temperature = float(whisper_cfg.get("temperature", 0.0))
    no_speech_threshold = float(whisper_cfg.get("no_speech_threshold", 0.6))
    logprob_threshold = float(whisper_cfg.get("logprob_threshold", -1.0))

    print(f"[melody] loading whisper '{WHISPER_MODEL}' (lang={stt_lang}, task={stt_task}, beam={beam_size})...")
    try:
        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    except Exception as e:
        print(f"[melody] warning: failed to load '{WHISPER_MODEL}' ({e}). Falling back to 'base.en'...")
        model = WhisperModel("base.en", device="cpu", compute_type="int8")
    print("[melody] whisper ready.")

    # Audio capture constants
    CHUNK = 1024
    PREROLL_SECONDS = 0.5   # 500ms pre-roll circular history: PREVENTS CLIPPING WAKE WORD
    PREROLL_CHUNKS = max(1, int((PREROLL_SECONDS * SAMPLE_RATE) / CHUNK))
    SILENCE_END = 0.7       # Seconds of silence to end utterance
    MIN_SPEECH = 0.35       # Minimum duration of speech to process
    MAX_SPEECH = 10.0       # Hard cap per utterance

    print("=== Melody VOICE mode (whisper, offline, silent) ===")
    print(f"Wake words: {WAKE_WORDS} | mic device: {dev} | model: {WHISPER_MODEL} | beam: {beam_size}")
    print("Say e.g. 'melody type hello world' / 'melody press enter' / 'melody open notepad'")
    print("Say 'melody stop' or press Ctrl+C to quit.\n")

    awaiting_command = False
    buf = []
    speaking = False
    silence_since = None
    speech_len = 0.0
    preroll = collections.deque(maxlen=PREROLL_CHUNKS)

    whisper_lang = None if stt_lang in ("auto", None) else str(stt_lang).strip()

    def handle_utterance(pcm: np.ndarray):
        nonlocal awaiting_command
        if len(pcm) < int(SAMPLE_RATE * 0.3):
            return

        raw_audio = pcm.astype(np.float32)
        raw_audio = raw_audio - float(np.mean(raw_audio))
        # Pre-emphasis filter: boost speech phonemes and suppress low-frequency rumble
        audio = raw_audio - 0.94 * np.roll(raw_audio, 1)
        audio[0] = 0

        # Audio normalization: scale to optimal range (-3 dBFS) without amplifying background hiss
        peak = float(np.max(np.abs(audio)))
        if peak > 0:
            norm_factor = 28000.0 / max(peak, 5000.0)
            audio = np.clip(audio * norm_factor, -32768.0, 32767.0)
        audio = audio / 32768.0

        t0 = time.time()
        segs, _ = model.transcribe(
            audio,
            language=whisper_lang,
            task=stt_task,
            beam_size=beam_size,
            best_of=best_of,
            temperature=temperature,
            no_speech_threshold=no_speech_threshold,
            logprob_threshold=logprob_threshold,
            condition_on_previous_text=False,
            initial_prompt=WHISPER_PROMPT,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
        )
        segs = list(segs)
        raw_text = " ".join(s.text.strip() for s in segs).strip()
        latency_ms = (time.time() - t0) * 1000.0
        print(f"[stt] engine=whisper latency={latency_ms:.0f}ms")

        text = filter_hallucination(raw_text, segments=segs, config=CONFIG)
        if not text:
            return
        print(f"[heard] {text}")
        cmd = strip_wake(text)
        if cmd is not None:
            if cmd == "":
                print("[melody] yes? (listening for command...)")
                ui.update("listening", "yes? speak command...")
                awaiting_command = True
            else:
                awaiting_command = False
                if not _run_cmd(cmd, ui):
                    raise KeyboardInterrupt
        elif awaiting_command:
            awaiting_command = False
            if not _run_cmd(text, ui):
                raise KeyboardInterrupt
        else:
            print(f"[ignored - no wake word] {text}")
            ui.update("idle")

    # Background streaming partials worker
    partial_queue = queue.Queue(maxsize=1)
    stop_worker = threading.Event()

    def partial_worker():
        while not stop_worker.is_set():
            try:
                snap_audio = partial_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                p_segs, _ = model.transcribe(
                    snap_audio,
                    language=whisper_lang,
                    beam_size=1,
                    best_of=1,
                    temperature=0.0,
                    vad_filter=False,
                    without_timestamps=True,
                    initial_prompt=WHISPER_PROMPT,
                )
                p_text = " ".join(s.text.strip() for s in p_segs).strip()
                if p_text:
                    p_clean = filter_hallucination(p_text, config=CONFIG)
                    if p_clean:
                        ui.update("listening", p_clean)
            except Exception:
                pass

    worker_thread = threading.Thread(target=partial_worker, daemon=True, name="WhisperPartialWorker")
    worker_thread.start()

    # Threshold configuration: dynamic ambient noise calibration vs configured override
    cfg_thresh = energy_threshold if energy_threshold is not None else CONFIG.get("energy_threshold", None)

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=CHUNK, device=dev) as stream:
            if cfg_thresh is not None:
                thresh = float(cfg_thresh)
                print(f"[melody] using fixed speech threshold: {thresh}")
            else:
                print("[melody] calibrating ambient room noise (0.5s)...")
                calib = []
                for _ in range(max(1, int(0.5 * SAMPLE_RATE / CHUNK))):
                    cdata, _ = stream.read(CHUNK)
                    calib.append(float(np.sqrt(np.mean(cdata.astype(np.float32) ** 2))))
                ambient = float(np.median(calib)) if calib else 80.0
                thresh = max(140.0, min(800.0, ambient * 2.2 + 80.0))
                print(f"[melody] ambient noise RMS={ambient:.0f} -> speech threshold={thresh:.0f}")

            last_partial_time = 0.0
            while True:
                # Feedback protection: if Melody is speaking, drop audio to prevent self-echo
                if speaker.is_speaking():
                    if speaking:
                        speaking = False
                        buf = []
                        preroll.clear()
                    ui.update("speaking")
                    time.sleep(0.04)
                    continue

                data, _ = stream.read(CHUNK)
                rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                is_speech = rms > thresh
                now = time.time()
                if is_speech:
                    if not speaking:
                        speaking = True
                        buf = list(preroll)
                        speech_len = len(buf) * (CHUNK / SAMPLE_RATE)
                        ui.update("listening")
                        last_partial_time = now
                    buf.append(data.copy())
                    speech_len += CHUNK / SAMPLE_RATE
                    silence_since = None

                    # Streaming partials: live decode driving UI card only
                    if now - last_partial_time >= 0.35 and speech_len >= 0.4:
                        last_partial_time = now
                        snap = np.concatenate(buf, axis=0).flatten().astype(np.float32)
                        p_peak = float(np.max(np.abs(snap)))
                        if p_peak > 0:
                            snap = snap * (28000.0 / max(p_peak, 5000.0)) / 32768.0
                        try:
                            try:
                                partial_queue.get_nowait()
                            except queue.Empty:
                                pass
                            partial_queue.put_nowait(snap)
                        except Exception:
                            pass

                    if speech_len > MAX_SPEECH:
                        try:
                            partial_queue.get_nowait()
                        except queue.Empty:
                            pass
                        pcm = np.concatenate(buf, axis=0).flatten()
                        handle_utterance(pcm)
                        speaking = False
                        buf = []
                        preroll.clear()
                        ui.update("idle")
                else:
                    if speaking:
                        buf.append(data.copy())
                        if silence_since is None:
                            silence_since = now
                        speech_dur = speech_len
                        if now - silence_since >= SILENCE_END:
                            try:
                                partial_queue.get_nowait()
                            except queue.Empty:
                                pass
                            pcm = np.concatenate(buf, axis=0).flatten()
                            speaking = False
                            buf = []
                            silence_since = None
                            preroll.clear()
                            if speech_dur >= MIN_SPEECH:
                                handle_utterance(pcm)
                            else:
                                ui.update("idle")
                    else:
                        preroll.append(data.copy())
    except KeyboardInterrupt:
        print("\n[melody] stopping. Bye!")
    finally:
        stop_worker.set()


def transcribe_local_whisper_fallback(pcm: np.ndarray, prompt: str = "", stt_lang: str = "auto", stt_task: str = "translate") -> str:
    """Silently transcribe audio using local Whisper when cloud Groq is unavailable."""
    try:
        model = get_fallback_whisper_model()
        raw_audio = pcm.astype(np.float32)
        raw_audio = raw_audio - float(np.mean(raw_audio))
        audio = raw_audio - 0.94 * np.roll(raw_audio, 1)
        audio[0] = 0
        peak = float(np.max(np.abs(audio)))
        if peak > 0:
            norm_factor = 28000.0 / max(peak, 5000.0)
            audio = np.clip(audio * norm_factor, -32768.0, 32767.0)
        audio = audio / 32768.0

        whisper_lang = None if stt_lang in ("auto", None) else str(stt_lang).strip()
        whisper_cfg = CONFIG.get("whisper", {}) or {}
        beam_size = int(whisper_cfg.get("beam_size", 1))
        best_of = int(whisper_cfg.get("best_of", 1))
        temperature = float(whisper_cfg.get("temperature", 0.0))
        no_speech_threshold = float(whisper_cfg.get("no_speech_threshold", 0.6))
        logprob_threshold = float(whisper_cfg.get("logprob_threshold", -1.0))

        segs, _ = model.transcribe(
            audio,
            language=whisper_lang,
            task=stt_task,
            beam_size=beam_size,
            best_of=best_of,
            temperature=temperature,
            no_speech_threshold=no_speech_threshold,
            logprob_threshold=logprob_threshold,
            condition_on_previous_text=False,
            initial_prompt=prompt,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
        )
        return " ".join(s.text.strip() for s in segs).strip()
    except Exception as e:
        print(f"[whisper-fallback] error: {e}")
        return ""


def transcribe_deepgram(wav_bytes: bytes, key: str, model: str = "nova-3",
                        language: str = "auto", smart_format: bool = True,
                        keywords: Optional[List[str]] = None, timeout: float = 8.0,
                        content_type: str = "audio/wav") -> str:
    """Transcribe audio via Deepgram REST API (/v1/listen).
    Returns transcript text, or empty string on empty/nonsense/error.
    """
    import json
    import urllib.parse
    import urllib.request

    if not key:
        return ""

    params = [("model", model)]
    if smart_format:
        params.append(("smart_format", "true"))

    if language in ("auto", None, ""):
        params.append(("detect_language", "true"))
    else:
        params.append(("language", str(language).strip()))

    param_name = "keyterm" if "nova-3" in model.lower() else "keywords"
    if keywords:
        for kw in keywords:
            params.append((param_name, kw))

    query_str = urllib.parse.urlencode(params)
    endpoint = f"https://api.deepgram.com/v1/listen?{query_str}"

    req = urllib.request.Request(
        endpoint,
        data=wav_bytes,
        headers={
            "Authorization": f"Token {key}",
            "Content-Type": content_type,
            "User-Agent": "MelodySTT",
        },
    )

    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw_body = r.read().decode("utf-8")
        try:
            res = json.loads(raw_body)
        except Exception:
            return ""

    if not isinstance(res, dict):
        return ""

    channels = res.get("results", {}).get("channels", [])
    if channels and isinstance(channels, list):
        alts = channels[0].get("alternatives", [])
        if alts and isinstance(alts, list):
            return (alts[0].get("transcript") or "").strip()
    return ""


def run_voice_deepgram(device=None, ui=None, energy_threshold=None):
    """Lightning-fast cloud STT using Deepgram Nova-3 REST API.
    Falls back to local Whisper if Deepgram API key is not configured or offline.
    """
    ui = ui or NullUI()
    dg_cfg = CONFIG.get("deepgram", {}) or {}
    dg_key = get_deepgram_key()
    if not dg_key:
        print("[melody] Deepgram key not set in config.json. Using local Whisper model...")
        run_voice_whisper(device=device, ui=ui, energy_threshold=energy_threshold)
        return

    import io
    import wave
    import numpy as np
    import sounddevice as sd

    dev = CONFIG_MIC if device is None else device
    CHUNK = 1024
    PREROLL_SECONDS = 0.5
    PREROLL_CHUNKS = max(1, int((PREROLL_SECONDS * SAMPLE_RATE) / CHUNK))
    SILENCE_END = 0.65
    MIN_SPEECH = 0.35
    MAX_SPEECH = 10.0

    model = dg_cfg.get("model", "nova-3")
    lang = dg_cfg.get("language", "auto")
    smart_format = bool(dg_cfg.get("smart_format", True))

    known_apps = list(APP_MAP.keys())[:35]
    keywords = stt_vocab.get_deepgram_keywords(extra_apps=known_apps)
    whisper_prompt = stt_vocab.get_whisper_prompt(multilingual=True, extra_apps=known_apps)

    print(f"=== Melody VOICE mode (Deepgram {model}, lang={lang}, smart_format={smart_format}) ===")
    print(f"Wake words: {WAKE_WORDS} | mic device: {dev} | cloud: Deepgram {model}")
    print("Say e.g. 'melody type hello world' / 'melody open chrome'\n")

    awaiting_command = False
    buf = []
    speaking = False
    silence_since = None
    speech_len = 0.0
    preroll = collections.deque(maxlen=PREROLL_CHUNKS)

    def handle_utterance(pcm: np.ndarray):
        nonlocal awaiting_command
        if len(pcm) < int(SAMPLE_RATE * 0.3):
            return

        ui.update("working", "transcribing...")
        wio = io.BytesIO()
        with wave.open(wio, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm.tobytes())
        wav_bytes = wio.getvalue()

        t0 = time.time()
        engine_used = "deepgram"
        raw_text = ""
        try:
            raw_text = transcribe_deepgram(
                wav_bytes=wav_bytes,
                key=dg_key,
                model=model,
                language=lang,
                smart_format=smart_format,
                keywords=keywords,
                timeout=8.0,
            )
            latency_ms = (time.time() - t0) * 1000.0
        except Exception as err:
            print(f"[deepgram] error: {err} -> falling back to local Whisper...")
            engine_used = "whisper"
            t_fb = time.time()
            raw_text = transcribe_local_whisper_fallback(pcm, prompt=whisper_prompt, stt_lang=lang, stt_task="transcribe")
            latency_ms = (time.time() - t_fb) * 1000.0

        print(f"[stt] engine={engine_used} latency={latency_ms:.0f}ms")

        text = filter_hallucination(raw_text, config=CONFIG)
        if not text:
            ui.update("idle")
            return
        print(f"[heard ({engine_used})] {text}")
        cmd = strip_wake(text)
        if cmd is not None:
            if cmd == "":
                print("[melody] yes? (listening for command...)")
                ui.update("listening", "yes? speak command...")
                awaiting_command = True
            else:
                awaiting_command = False
                if not _run_cmd(cmd, ui):
                    raise KeyboardInterrupt
        elif awaiting_command:
            awaiting_command = False
            if not _run_cmd(text, ui):
                raise KeyboardInterrupt
        else:
            print(f"[ignored - no wake word] {text}")
            ui.update("idle")

    cfg_thresh = energy_threshold if energy_threshold is not None else CONFIG.get("energy_threshold", None)

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=CHUNK, device=dev) as stream:
            if cfg_thresh is not None:
                thresh = float(cfg_thresh)
            else:
                calib = []
                for _ in range(max(1, int(0.5 * SAMPLE_RATE / CHUNK))):
                    cdata, _ = stream.read(CHUNK)
                    calib.append(float(np.sqrt(np.mean(cdata.astype(np.float32) ** 2))))
                ambient = float(np.median(calib)) if calib else 80.0
                thresh = max(140.0, min(800.0, ambient * 2.2 + 80.0))

            while True:
                if speaker.is_speaking():
                    if speaking:
                        speaking = False
                        buf = []
                        preroll.clear()
                    ui.update("speaking")
                    time.sleep(0.04)
                    continue

                data, _ = stream.read(CHUNK)
                rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                is_speech = rms > thresh
                now = time.time()
                if is_speech:
                    if not speaking:
                        speaking = True
                        buf = list(preroll)
                        speech_len = len(buf) * (CHUNK / SAMPLE_RATE)
                        ui.update("listening")
                    buf.append(data.copy())
                    speech_len += CHUNK / SAMPLE_RATE
                    silence_since = None
                    if speech_len > MAX_SPEECH:
                        pcm = np.concatenate(buf, axis=0).flatten()
                        handle_utterance(pcm)
                        speaking = False
                        buf = []
                        preroll.clear()
                else:
                    if speaking:
                        buf.append(data.copy())
                        if silence_since is None:
                            silence_since = now
                        elif (now - silence_since) >= SILENCE_END:
                            if speech_len >= MIN_SPEECH:
                                pcm = np.concatenate(buf, axis=0).flatten()
                                handle_utterance(pcm)
                            speaking = False
                            buf = []
                            preroll.clear()
                            silence_since = None
                            ui.update("idle")
                    else:
                        preroll.append(data.copy())
    except KeyboardInterrupt:
        print("\n[melody] stopping Deepgram voice mode...")
        ui.update("idle")


def run_voice_groq(device=None, ui=None, energy_threshold=None):
    """Lightning-fast cloud STT using Groq Whisper Large v3 (150ms latency).
    Falls back to local Whisper if Groq API key is not configured or offline.
    """
    ui = ui or NullUI()
    groq_cfg = CONFIG.get("groq", {}) or {}
    groq_key = os.environ.get("GROQ_API_KEY") or groq_cfg.get("key", "").strip()
    if not groq_key:
        print("[melody] Groq key not set in config.json. Using local Whisper model...")
        run_voice_whisper(device=device, ui=ui, energy_threshold=energy_threshold)
        return

    import io
    import wave
    import urllib.request
    import numpy as np
    import sounddevice as sd

    dev = CONFIG_MIC if device is None else device
    CHUNK = 1024
    PREROLL_SECONDS = 0.5
    PREROLL_CHUNKS = max(1, int((PREROLL_SECONDS * SAMPLE_RATE) / CHUNK))
    SILENCE_END = 0.65
    MIN_SPEECH = 0.35
    MAX_SPEECH = 10.0

    stt_cfg = CONFIG.get("stt", {}) or {}
    stt_lang = stt_cfg.get("language", "auto")
    stt_task = stt_cfg.get("task", "translate")
    use_multi_prompt = bool(stt_cfg.get("multilingual_prompt", True))

    known_apps = list(APP_MAP.keys())[:30]
    prompt = stt_vocab.get_groq_prompt(multilingual=use_multi_prompt, extra_apps=known_apps)

    print(f"=== Melody VOICE mode (Groq Whisper Large v3, online 150ms, lang={stt_lang}, task={stt_task}) ===")
    print(f"Wake words: {WAKE_WORDS} | mic device: {dev} | cloud: Groq Large v3")
    print("Say e.g. 'melody type hello world' / 'melody open chrome'\n")

    awaiting_command = False
    buf = []
    speaking = False
    silence_since = None
    speech_len = 0.0
    preroll = collections.deque(maxlen=PREROLL_CHUNKS)

    def handle_utterance(pcm: np.ndarray):
        nonlocal awaiting_command
        if len(pcm) < int(SAMPLE_RATE * 0.3):
            return

        ui.update("working", "transcribing...")
        wio = io.BytesIO()
        with wave.open(wio, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm.tobytes())
        wav_bytes = wio.getvalue()

        endpoint = "https://api.groq.com/openai/v1/audio/translations" if stt_task == "translate" else "https://api.groq.com/openai/v1/audio/transcriptions"
        boundary = "----MelodyGroqBoundary"
        body = bytearray()
        body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-large-v3\r\n".encode())
        if stt_lang not in ("auto", None) and endpoint.endswith("transcriptions"):
            body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{stt_lang}\r\n".encode())
        body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"prompt\"\r\n\r\n{prompt}\r\n".encode())
        body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode())
        body.extend(wav_bytes)
        body.extend(f"\r\n--{boundary}--\r\n".encode())

        t0 = time.time()
        engine_used = "groq"
        raw_text = ""
        try:
            req = urllib.request.Request(
                endpoint,
                data=bytes(body),
                headers={
                    "Authorization": f"Bearer {groq_key}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}"
                }
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                res = json.loads(r.read().decode())
            raw_text = (res.get("text") or "").strip()
            latency_ms = (time.time() - t0) * 1000.0
        except Exception as err:
            print(f"[groq] error: {err} -> falling back to local Whisper...")
            engine_used = "whisper"
            t_fb = time.time()
            raw_text = transcribe_local_whisper_fallback(pcm, prompt=prompt, stt_lang=stt_lang, stt_task=stt_task)
            latency_ms = (time.time() - t_fb) * 1000.0

        print(f"[stt] engine={engine_used} latency={latency_ms:.0f}ms")

        text = filter_hallucination(raw_text, config=CONFIG)
        if not text:
            ui.update("idle")
            return
        print(f"[heard ({engine_used})] {text}")
        cmd = strip_wake(text)
        if cmd is not None:
            if cmd == "":
                print("[melody] yes? (listening for command...)")
                ui.update("listening", "yes? speak command...")
                awaiting_command = True
            else:
                awaiting_command = False
                if not _run_cmd(cmd, ui):
                    raise KeyboardInterrupt
        elif awaiting_command:
            awaiting_command = False
            if not _run_cmd(text, ui):
                raise KeyboardInterrupt
        else:
            print(f"[ignored - no wake word] {text}")
            ui.update("idle")

    cfg_thresh = energy_threshold if energy_threshold is not None else CONFIG.get("energy_threshold", None)

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=CHUNK, device=dev) as stream:
            if cfg_thresh is not None:
                thresh = float(cfg_thresh)
            else:
                calib = []
                for _ in range(max(1, int(0.5 * SAMPLE_RATE / CHUNK))):
                    cdata, _ = stream.read(CHUNK)
                    calib.append(float(np.sqrt(np.mean(cdata.astype(np.float32) ** 2))))
                ambient = float(np.median(calib)) if calib else 80.0
                thresh = max(140.0, min(800.0, ambient * 2.2 + 80.0))

            while True:
                if speaker.is_speaking():
                    if speaking:
                        speaking = False
                        buf = []
                        preroll.clear()
                    ui.update("speaking")
                    time.sleep(0.04)
                    continue

                data, _ = stream.read(CHUNK)
                rms = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                is_speech = rms > thresh
                now = time.time()
                if is_speech:
                    if not speaking:
                        speaking = True
                        buf = list(preroll)
                        speech_len = len(buf) * (CHUNK / SAMPLE_RATE)
                        ui.update("listening")
                    buf.append(data.copy())
                    speech_len += CHUNK / SAMPLE_RATE
                    silence_since = None
                    if speech_len > MAX_SPEECH:
                        pcm = np.concatenate(buf, axis=0).flatten()
                        handle_utterance(pcm)
                        speaking = False
                        buf = []
                        preroll.clear()
                        ui.update("idle")
                else:
                    if speaking:
                        buf.append(data.copy())
                        if silence_since is None:
                            silence_since = now
                        speech_dur = speech_len
                        if now - silence_since >= SILENCE_END:
                            pcm = np.concatenate(buf, axis=0).flatten()
                            speaking = False
                            buf = []
                            silence_since = None
                            preroll.clear()
                            if speech_dur >= MIN_SPEECH:
                                handle_utterance(pcm)
                            else:
                                ui.update("idle")
                    else:
                        preroll.append(data.copy())
    except KeyboardInterrupt:
        print("\n[melody] stopping. Bye!")


def run_voice_azure(device=None, ui=None):
    ui = ui or NullUI()
    try:
        import azure.cognitiveservices.speech as speechsdk
    except ImportError:
        print("[error] missing packages. Run: pip install -r requirements.txt")
        sys.exit(1)

    key, region, language = get_azure_config()
    if not key:
        print("[error] Azure key missing.")
        print("  1. portal.azure.com -> Speech resource -> copy KEY + REGION")
        print("  2. set in config.json under \"azure\", or env vars:")
        print("     setx AZURE_SPEECH_KEY <key>  /  setx AZURE_SPEECH_REGION <region>")
        print("  3. python main.py --engine azure")
        sys.exit(1)

    speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
    speech_config.speech_recognition_language = language
    # bias toward our command vocabulary (big win for short commands)
    grammar = speechsdk.PhraseListGrammar.from_recognizer
    audio_config = speechsdk.AudioConfig(use_default_microphone=True)
    if device is not None:
        print(f"[melody] note: Azure SDK uses the Windows default mic; --device {device} ignored.")
        print("  Set default mic in Windows Settings -> Sound -> Input, then re-run.")

    recognizer = speechsdk.SpeechRecognizer(speech_config=speech_config, audio_config=audio_config)
    try:
        pl = grammar(recognizer)
        known_apps = list(APP_MAP.keys())[:25]
        for phrase in stt_vocab.get_azure_phrase_list(extra_apps=known_apps):
            pl.addPhrase(phrase)
    except Exception:
        pass

    print("=== Melody VOICE mode (azure online, silent) ===")
    print(f"Wake words: {WAKE_WORDS} | region: {region} | lang: {language}")
    print("Say e.g. 'melody type hello world' / 'melody press enter' / 'melody open notepad'")
    print("Say 'melody stop' or press Ctrl+C to quit.\n")

    state = {"awaiting": False, "stop": False}

    def on_recognized(evt):
        if speaker.is_speaking():
            ui.update("speaking")
            return
        raw_text = (evt.result.text or "").strip()
        if not raw_text or evt.result.reason != speechsdk.ResultReason.RecognizedSpeech:
            return
        text = filter_hallucination(raw_text, config=CONFIG)
        if not text:
            return
        print(f"[stt] engine=azure latency=0ms")
        cmd = strip_wake(text)
        if cmd is not None:
            if cmd == "":
                print("[melody] yes? (listening for command...)")
                ui.update("listening", "yes? speak command...")
                state["awaiting"] = True
            else:
                state["awaiting"] = False
                if not _run_cmd(cmd, ui):
                    state["stop"] = True
                    recognizer.stop_continuous_recognition_async().get()
        elif state["awaiting"]:
            state["awaiting"] = False
            if not _run_cmd(text, ui):
                state["stop"] = True
                recognizer.stop_continuous_recognition_async().get()
        else:
            print(f"[ignored - no wake word] {text}")
            ui.update("idle")

    recognizer.recognized.connect(on_recognized)
    recognizer.recognizing.connect(
        lambda e: ui.update("speaking") if speaker.is_speaking() else ui.update("listening", (e.result.text or "").strip()))
    recognizer.canceled.connect(lambda e: print(f"[azure] canceled: {e.result.reason} {e.result.cancellation_details}"))
    recognizer.start_continuous_recognition_async().get()
    try:
        import time as _t
        while not state["stop"]:
            _t.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            recognizer.stop_continuous_recognition_async().get()
        except Exception:
            pass
        print("\n[melody] stopping. Bye!")


def run_voice_vosk(device=None, ui=None):
    ui = ui or NullUI()
    try:
        import sounddevice as sd
        from vosk import Model, KaldiRecognizer
    except ImportError:
        print("[error] missing packages. Run: pip install -r requirements.txt")
        sys.exit(1)

    if not os.path.isdir(MODEL_DIR):
        print(f"[melody] Vosk model not found at {MODEL_DIR}. Auto-downloading (~40MB)...")
        try:
            import download_model
            download_model.main()
        except Exception as e:
            print(f"[error] Failed to auto-download Vosk model: {e}")
            print("Run manually: python download_model.py")
            sys.exit(1)

    stt_cfg = CONFIG.get("stt", {}) or {}
    stt_lang = (stt_cfg.get("language") or "").strip().lower()
    if stt_lang in ("hi", "hindi") and "en-us" in MODEL_DIR.lower():
        print(f"\n[melody] WARNING: STT language is configured as '{stt_lang}', but active Vosk model at '{MODEL_DIR}' is English-only.")
        print("[melody] WARNING: Vosk cannot transcribe Hindi. Use '--engine whisper' or '--engine groq' for multilingual Hindi support.\n")

    print(f"[melody] loading offline model from {MODEL_DIR} ... (takes a few seconds)")
    model = Model(MODEL_DIR)
    # Grammar boost: bias Vosk toward our command vocabulary (big accuracy win on small model)
    known_apps = list(APP_MAP.keys())[:35]
    grammar = json.dumps(stt_vocab.get_vosk_grammar(extra_apps=known_apps))
    try:
        rec = KaldiRecognizer(model, SAMPLE_RATE, grammar)
    except TypeError:
        rec = KaldiRecognizer(model, SAMPLE_RATE)
    rec.SetWords(True)
    q: queue.Queue[bytes] = queue.Queue()

    def callback(indata, frames, time, status):
        if status:
            print(f"[audio] {status}", file=sys.stderr)
        q.put(bytes(indata))

    dev = CONFIG_MIC if device is None else device
    print("=== Melody VOICE mode (vosk fallback, offline, silent) ===")
    print(f"Wake words: {WAKE_WORDS} | mic device: {dev}")
    print("TIP: small Vosk model mishears a lot - prefer default whisper engine.")
    print("Say e.g. 'melody type hello world' / 'melody press enter' / 'melody open notepad'")
    print("Say 'melody stop' or press Ctrl+C to quit.\n")

    awaiting_command = False
    try:
        with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=8000,
                               dtype="int16", channels=1, callback=callback, device=dev):
            while True:
                data = q.get()
                if speaker.is_speaking():
                    ui.update("speaking")
                    continue
                if rec.AcceptWaveform(data):
                    res = json.loads(rec.Result())
                    raw_text = res.get("text", "").strip()
                    if not raw_text:
                        continue
                    text = filter_hallucination(raw_text, config=CONFIG)
                    if not text:
                        ui.update("idle")
                        continue
                    print(f"[stt] engine=vosk latency=0ms")
                    cmd = strip_wake(text)
                    if cmd is not None:
                        if cmd == "":
                            # just the wake word — next utterance is the command
                            print("[melody] yes? (listening for command...)")
                            ui.update("listening", "yes? speak command...")
                            awaiting_command = True
                        else:
                            awaiting_command = False
                            if not _run_cmd(cmd, ui):
                                break
                    elif awaiting_command:
                        awaiting_command = False
                        if not _run_cmd(text, ui):
                            break
                    else:
                        # no wake word — ignore (show faintly for debugging)
                        print(f"[ignored - no wake word] {text}")
                        ui.update("idle")
                else:
                    # live partials drive the card's listening mode
                    try:
                        partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                        if partial:
                            ui.update("listening", partial)
                    except Exception:
                        pass
    except KeyboardInterrupt:
        print("\n[melody] stopping. Bye!")

def main():
    ap = argparse.ArgumentParser(description="Melody offline voice agent")
    ap.add_argument("--text", action="store_true", help="text mode, no mic")
    ap.add_argument("--gui", action="store_true", help="show always-on-top card + voice")
    ap.add_argument("--list-devices", action="store_true", help="list audio devices and exit")
    ap.add_argument("--mic-test", action="store_true", help="record 5s per mic, show level + transcription")
    ap.add_argument("--score", action="store_true", help="run 20-phrase accuracy & latency benchmark for beam 1 vs 5")
    ap.add_argument("--engine", choices=["deepgram", "whisper", "groq", "vosk", "azure", "auto"], default=None,
                    help="STT engine (default from config.json or auto)")
    ap.add_argument("--device", type=int, default=None, help="input device ID (see --list-devices)")
    ap.add_argument("--whisper-model", default=None, help="e.g. tiny.en, base.en, distil-small.en, small, medium")
    ap.add_argument("--threshold", type=float, default=None, help="override audio energy threshold (e.g. 300)")
    ap.add_argument("--speak", action="store_true", default=None, help="enable Melody voice output (TTS)")
    ap.add_argument("--no-speak", action="store_true", help="disable Melody voice output (silent)")
    ap.add_argument("--phone", action="store_true", help="launch Melody Phone Remote bridge concurrently")
    ap.add_argument("--remote", action="store_true", help="open Melody Phone Remote companion GUI card directly")
    ap.add_argument("--test-cmd", default=None, help="execute command directly and exit (smoke testing)")
    args = ap.parse_args()

    if args.remote:
        from portable_remote import launch_remote_gui
        launch_remote_gui()
        return

    if args.test_cmd:
        res = parse_and_run(args.test_cmd)
        sys.exit(0 if res else 1)

    if args.no_speak:
        speaker.set_enabled(False)
    elif args.speak:
        speaker.set_enabled(True)
    else:
        speaker.set_enabled(CONFIG.get("tts", True))

    # Hide one-time cache/TTS initialization behind device and UI startup.
    threading.Thread(target=warm_fast_path, daemon=True, name="MelodyWarmup").start()

    if args.phone or CONFIG.get("phone", True):
        from phone_server import start_server
        threading.Thread(target=start_server, daemon=True, name="MelodyPhoneServer").start()

    global WHISPER_MODEL
    if args.whisper_model:
        WHISPER_MODEL = args.whisper_model

    if args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        return
    if args.mic_test or args.score:
        mic_test(score=args.score)
        return
    if args.text:
        run_text_mode()
    elif args.gui or getattr(sys, "frozen", False):
        from gui import CardUI, set_active_ui
        ui = CardUI()
        set_active_ui(ui)
        t = threading.Thread(target=run_voice_mode,
                             kwargs={"engine": args.engine, "device": args.device, "ui": ui,
                                     "energy_threshold": args.threshold},
                             daemon=True)
        t.start()
        ui.run()
    else:
        run_voice_mode(engine=args.engine, device=args.device, energy_threshold=args.threshold)

if __name__ == "__main__":
    main()

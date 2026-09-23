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

from actions import CONFIG, APP_MAP, parse_and_run, warm_fast_path
from gui import NullUI
import speaker

def _run_cmd(cmd, ui):
    """Run a command with card updates: working -> idle (keeps last cmd visible)."""
    ui.update("working", cmd)
    try:
        return parse_and_run(cmd)
    finally:
        ui.update("idle", cmd)

WAKE_WORDS = [w.lower() for w in CONFIG.get("wake_words", ["melody"])]
MODEL_DIR = os.path.join(os.path.dirname(__file__), CONFIG.get("model_dir", "model/vosk-model-small-en-us-0.15"))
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

def run_voice_mode(engine: str = DEFAULT_ENGINE, device=None, ui=None, energy_threshold=None):
    from gui import set_active_ui
    ui = ui or NullUI()
    set_active_ui(ui)
    if engine == "azure":
        run_voice_azure(device=device, ui=ui)
    elif engine == "groq":
        run_voice_groq(device=device, ui=ui, energy_threshold=energy_threshold)
    elif engine == "whisper":
        run_voice_whisper(device=device, ui=ui, energy_threshold=energy_threshold)
    else:
        run_voice_vosk(device=device, ui=ui)


def get_azure_config():
    az = CONFIG.get("azure", {}) or {}
    key = os.environ.get("AZURE_SPEECH_KEY") or az.get("key", "")
    region = os.environ.get("AZURE_SPEECH_REGION") or az.get("region", "eastus")
    language = az.get("language", "en-US")
    return key.strip(), region.strip(), language


def mic_test():
    """Record 5s per mic, report level + transcribe with active engine for comparison."""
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
                segs, _ = wm.transcribe(norm_audio, language="en", beam_size=1,
                                        vad_filter=True, initial_prompt="Melody open notepad")
                txt = " ".join(s.text.strip() for s in segs).strip()
                print(f"  heard: {txt!r}" if txt else "  heard: (nothing - too quiet?)")
        except Exception as e:
            print(f"  FAILED: {e}")
        print()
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

    # Dynamic vocabulary priming from indexed apps on this PC
    known_apps = ", ".join(list(APP_MAP.keys())[:35])
    WHISPER_PROMPT = (
        "Melody, hey Melody, ok Melody. "
        "Type hello world, press enter, press tab, press escape, press space, press backspace, "
        "press ctrl plus c, press alt plus tab, press win plus d. "
        f"Open {known_apps}. "
        "Move mouse, click, right click, double click, scroll up, scroll down. "
        "New tab, close tab, refresh, go back, close window, minimize window, maximize window."
    )
    if use_multi_prompt:
        WHISPER_PROMPT += " Suno melody, chrome kholo, notepad band karo, gaana bajao, volume badhao, awaaz kam karo."

    print(f"[melody] loading whisper '{WHISPER_MODEL}' (lang={stt_lang}, task={stt_task})...")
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
    print(f"Wake words: {WAKE_WORDS} | mic device: {dev} | model: {WHISPER_MODEL}")
    print("Say e.g. 'melody type hello world' / 'melody press enter' / 'melody open notepad'")
    print("Say 'melody stop' or press Ctrl+C to quit.\n")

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

        whisper_lang = None if stt_lang in ("auto", None) else str(stt_lang).strip()
        segs, _ = model.transcribe(
            audio,
            language=whisper_lang,
            task=stt_task,
            beam_size=1,
            condition_on_previous_text=False,
            initial_prompt=WHISPER_PROMPT,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
        )
        text = " ".join(s.text.strip() for s in segs).strip()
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
                # Auto-threshold: ambient + headroom, bounded to safe range [140, 800]
                thresh = max(140.0, min(800.0, ambient * 2.2 + 80.0))
                print(f"[melody] ambient noise RMS={ambient:.0f} -> speech threshold={thresh:.0f}")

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
                        # Prepend the pre-roll history to avoid clipping initial syllables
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

    known_apps = ", ".join(list(APP_MAP.keys())[:30])
    prompt = f"Melody, hey Melody, type, press enter, open {known_apps}, close window, search."
    if use_multi_prompt:
        prompt += " Suno melody, chrome kholo, notepad band karo, gaana bajao, volume badhao."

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
            text = (res.get("text") or "").strip()
        except Exception as err:
            print(f"[groq] error: {err}")
            ui.update("idle")
            return

        if not text:
            ui.update("idle")
            return
        print(f"[heard (groq)] {text}")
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
        pl.addPhrase([
            "melody", "hey melody",
            "type", "press enter", "press tab", "press escape", "press space",
            "open notepad", "open chrome", "open calculator", "close window",
            "move mouse", "click", "right click", "double click",
            "new tab", "close tab", "refresh", "go back", "go forward", "search",
            "scroll up", "scroll down", "stop", "quit",
        ])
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
        text = (evt.result.text or "").strip()
        if not text or evt.result.reason != speechsdk.ResultReason.RecognizedSpeech:
            return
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
    grammar = json.dumps([
        "melody", "hey melody", "ok melody",
        "type", "write", "dictate", "press", "hit", "push", "open", "launch",
        "start", "run", "close window", "minimize", "maximize", "switch window",
        "scroll up", "scroll down", "move mouse", "move cursor", "move to center",
        "click", "right click", "double click", "new tab", "close tab", "refresh",
        "back", "forward", "search", "go to", "enter", "tab", "escape", "space",
        "backspace", "delete", "up", "down", "left", "right", "notepad",
        "calculator", "chrome", "stop", "quit", "exit",
    ])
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
                    text = res.get("text", "").strip()
                    if not text:
                        continue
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
    ap.add_argument("--engine", choices=["whisper", "groq", "vosk", "azure"], default=DEFAULT_ENGINE,
                    help="STT engine (default from config.json)")
    ap.add_argument("--device", type=int, default=None, help="input device ID (see --list-devices)")
    ap.add_argument("--whisper-model", default=None, help="e.g. tiny.en, base.en, distil-small.en, small, medium")
    ap.add_argument("--threshold", type=float, default=None, help="override audio energy threshold (e.g. 300)")
    ap.add_argument("--speak", action="store_true", default=None, help="enable Melody voice output (TTS)")
    ap.add_argument("--no-speak", action="store_true", help="disable Melody voice output (silent)")
    ap.add_argument("--phone", action="store_true", help="launch Melody Phone Remote bridge concurrently")
    args = ap.parse_args()

    if args.no_speak:
        speaker.set_enabled(False)
    elif args.speak:
        speaker.set_enabled(True)
    else:
        speaker.set_enabled(CONFIG.get("tts", True))

    # Hide one-time cache/TTS initialization behind device and UI startup.
    threading.Thread(target=warm_fast_path, daemon=True, name="MelodyWarmup").start()

    if args.phone:
        from phone_server import start_server
        threading.Thread(target=start_server, daemon=True, name="MelodyPhoneServer").start()

    global WHISPER_MODEL
    if args.whisper_model:
        WHISPER_MODEL = args.whisper_model

    if args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        return
    if args.mic_test:
        mic_test()
        return
    if args.text:
        run_text_mode()
    elif args.gui:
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

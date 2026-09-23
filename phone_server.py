"""Melody Phone Remote Server
Connects your smartphone to Melody over your local Wi-Fi.
Zero installation needed on the phone — opens as a responsive PWA in mobile browser.
Features:
- Giant glowing voice mic (uses phone mic to transcribe & control PC)
- Text command input
- Quick action deck (volume, media, window management, lock)
- Live PC screen snapshot preview
- Live feedback and command activity log
- Terminal QR code display for instant connection
"""
import io
import json
import os
import queue
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
except Exception:
    pass

import pyautogui
from actions import CONFIG, APP_MAP, parse_and_run, get_pending_question
import speaker
from melody_logo_data import LOGO_DATA_URI, LOGO_PNG_BYTES

PORT = 8080
_LAST_COMMAND = "None"
_COMMAND_HISTORY = []
_HISTORY_LOCK = threading.Lock()
_PENDING_PHONE_SPEECH = []
_SPEECH_LOCK = threading.Lock()
_COMMAND_QUEUE = queue.Queue()
_COMMAND_WORKER = None
_COMMAND_WORKER_LOCK = threading.Lock()
_VOICE_LOCK = threading.Lock()
_VOICE_PENDING = None
_VOICE_TIMER = None
_VOICE_GENERATION = 0
_RECENT_VOICE_COMMANDS = {}
VOICE_DEBOUNCE_SECONDS = 0.65
VOICE_DEDUPE_SECONDS = 1.5
_DG_DAY = ""
_DG_COUNT = 0
_DG_WARN_AT = 200
_DG_MAX_BYTES = 5 * 1024 * 1024


def transcribe_phone_audio(audio_bytes: bytes, content_type: str = "audio/webm") -> str:
    """Transcribe phone mic audio via the shared Deepgram key (multilingual).
    Returns transcript text, or "" on any failure (missing key, network, empty).
    Never raises - callers treat "" as 'try again'."""
    global _DG_DAY, _DG_COUNT
    try:
        if not audio_bytes:
            return ""
        today = time.strftime("%Y-%m-%d")
        if today != _DG_DAY:
            _DG_DAY, _DG_COUNT = today, 0
        _DG_COUNT += 1
        if _DG_COUNT == _DG_WARN_AT + 1:
            print(f"[phone] note: {_DG_COUNT} Deepgram calls today - credits check recommended")
        from main import transcribe_deepgram, get_deepgram_key
        key = get_deepgram_key()
        if not key:
            return ""
        try:
            import stt_vocab
            kws = stt_vocab.get_deepgram_keywords() or []
        except Exception:
            kws = []
        return (transcribe_deepgram(
            audio_bytes, key, model="nova-3", language="multi",
            smart_format=True, keywords=kws, timeout=8.0,
            content_type=content_type or "audio/webm",
        ) or "").strip()
    except Exception as e:
        print(f"[phone] transcribe error: {e}")
        return ""


def _normalized_command(text):
    return " ".join(str(text).lower().split())


def _merge_growing_command(old, new):
    """Keep the longer version when speech recognition finalizes growing fragments."""
    old_norm, new_norm = _normalized_command(old), _normalized_command(new)
    if old_norm == new_norm:
        return new if len(new) >= len(old) else old
    if new_norm.startswith(old_norm + " "):
        return new
    if old_norm.startswith(new_norm + " "):
        return old
    return None


def _command_worker():
    while True:
        cmd, source = _COMMAND_QUEUE.get()
        try:
            now = time.monotonic()
            if source.startswith("voice"):
                key = _normalized_command(cmd)
                with _VOICE_LOCK:
                    last_seen = _RECENT_VOICE_COMMANDS.get(key, 0)
                    _RECENT_VOICE_COMMANDS[key] = now
                    stale = [k for k, ts in _RECENT_VOICE_COMMANDS.items()
                             if now - ts > VOICE_DEDUPE_SECONDS * 4]
                    for stale_key in stale:
                        _RECENT_VOICE_COMMANDS.pop(stale_key, None)
                if now - last_seen < VOICE_DEDUPE_SECONDS:
                    print(f"[phone] dropped duplicate voice command: {cmd!r}")
                    continue
            parse_and_run(cmd)
        finally:
            _COMMAND_QUEUE.task_done()


def _ensure_command_worker():
    global _COMMAND_WORKER
    with _COMMAND_WORKER_LOCK:
        if _COMMAND_WORKER is None or not _COMMAND_WORKER.is_alive():
            _COMMAND_WORKER = threading.Thread(
                target=_command_worker, daemon=True, name="MelodyCommandWorker"
            )
            _COMMAND_WORKER.start()


def _flush_voice_command(generation):
    global _VOICE_PENDING, _VOICE_TIMER
    with _VOICE_LOCK:
        if generation != _VOICE_GENERATION or not _VOICE_PENDING:
            return
        cmd = _VOICE_PENDING
        _VOICE_PENDING = None
        _VOICE_TIMER = None
    _COMMAND_QUEUE.put((cmd, "voice"))


def enqueue_command(cmd, source="voice"):
    """Serialize actions and debounce growing phone speech fragments."""
    global _VOICE_PENDING, _VOICE_TIMER, _VOICE_GENERATION
    _ensure_command_worker()
    source = source if source in ("voice", "voice_final", "text", "quick") else "voice"
    if source != "voice":
        _COMMAND_QUEUE.put((cmd, source))
        return "queued"

    with _VOICE_LOCK:
        if _VOICE_TIMER is not None:
            _VOICE_TIMER.cancel()
        if _VOICE_PENDING:
            merged = _merge_growing_command(_VOICE_PENDING, cmd)
            if merged:
                _VOICE_PENDING = merged
            else:
                _COMMAND_QUEUE.put((_VOICE_PENDING, "voice"))
                _VOICE_PENDING = cmd
        else:
            _VOICE_PENDING = cmd
        _VOICE_GENERATION += 1
        generation = _VOICE_GENERATION
        _VOICE_TIMER = threading.Timer(
            VOICE_DEBOUNCE_SECONDS, _flush_voice_command, args=(generation,)
        )
        _VOICE_TIMER.daemon = True
        timer = _VOICE_TIMER
    timer.start()
    return "buffering"

def _on_melody_speech(text: str):
    with _SPEECH_LOCK:
        _PENDING_PHONE_SPEECH.append(text)

speaker.add_listener(_on_melody_speech)


def get_local_ip():
    """Determine local IPv4 address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not actually establish connection; simply routes to public IP
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def start_cloudflare_tunnel(port: int):
    """Launch Cloudflare Quick Tunnel and return public HTTPS URL."""
    candidates = [
        os.path.join(getattr(sys, "_MEIPASS", ""), "cloudflared.exe") if hasattr(sys, "_MEIPASS") else None,
        os.path.join(os.path.dirname(sys.executable), "cloudflared.exe") if getattr(sys, "frozen", False) else None,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "cloudflared.exe"),
    ]
    cf_path = next((c for c in candidates if c and os.path.exists(c)), None)
    if not cf_path:
        return None, None
    try:
        import subprocess
        import re
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        p = subprocess.Popen(
            [cf_path, "tunnel", "--url", f"http://127.0.0.1:{port}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=flags
        )
        t0 = time.time()
        for line in p.stdout:
            m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
            if m:
                return m.group(0), p
            if time.time() - t0 > 15:
                break
    except Exception as e:
        print(f"[tunnel] error starting cloudflared: {e}")
    return None, None


def print_qr_banner(local_url: str, public_url: str = None):
    """Print ASCII QR Code, save high-res PNG and auto-open it on screen for 100% reliable scanning."""
    target_url = public_url if public_url else local_url
    print("\n" + "=" * 65)
    print("        MELODY PHONE REMOTE BRIDGE - READY TO CONNECT")
    print("=" * 65)
    if public_url:
        print("\n  >> PUBLIC HTTPS LINK (Different Wi-Fi / 4G / 5G / Anywhere):")
        print(f"  {public_url}")
    print("\n  >> LOCAL WI-FI LINK (Same Wi-Fi Network):")
    print(f"  {local_url}\n")

    # 1. Save crisp PNG QR code
    base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    try:
        import qrcode
        qr = qrcode.QRCode(box_size=10, border=3)
        qr.add_data(target_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        qr_file = os.path.join(base_dir, "qr_code.png")
        try:
            img.save(qr_file)
            print(f"  [qr] saved high-resolution image to: {qr_file}")
            if os.environ.get("MELODY_GUI") != "1":
                os.startfile(qr_file)
                print("  [qr] opened QR code image on your screen!")
        except Exception:
            pass
    except Exception:
        pass

    # 2. Save text file with clickable link for easy copy-pasting
    try:
        url_file = os.path.join(base_dir, "REMOTE_URL.txt")
        with open(url_file, "w", encoding="utf-8") as f:
            f.write("MELODY PHONE REMOTE - CONNECTION LINKS\n")
            f.write("=" * 55 + "\n\n")
            if public_url:
                f.write("PUBLIC LINK (Recommended - Works on 4G/5G or any Wi-Fi):\n")
                f.write(f"{public_url}\n\n")
            f.write("LOCAL LINK (Works only when phone is on the exact same Wi-Fi):\n")
            f.write(f"{local_url}\n\n")
            f.write("=" * 55 + "\n")
            f.write("You can copy the link above and open it in your phone's browser!\n")
    except Exception:
        pass

    # 3. Terminal ASCII display
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(target_url)
        qr.make(fit=True)
        print("  Scan this QR Code with your phone camera:\n")
        qr.print_ascii(invert=True)
    except Exception:
        pass
    print("=" * 65 + "\n")


def capture_screenshot():
    """Capture a compressed JPEG of PC screen, or return SVG if screen is locked."""
    try:
        from PIL import ImageGrab, Image
        img = ImageGrab.grab()
        # Resize to 720px width using bilinear interpolation for ultra-low latency mobile streaming
        if img.width > 720:
            scale = 720.0 / img.width
            img = img.resize((720, int(img.height * scale)), resample=Image.BILINEAR)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=42, optimize=False)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        # Fallback SVG indicator if display is locked / headless
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">
            <rect width="640" height="360" fill="#111827"/>
            <text x="320" y="170" fill="#9ca3af" font-family="sans-serif" font-size="18" text-anchor="middle">PC Screen Unavailable</text>
            <text x="320" y="200" fill="#6b7280" font-family="sans-serif" font-size="14" text-anchor="middle">({e})</text>
        </svg>"""
        return svg.encode("utf-8"), "image/svg+xml"


# Mobile Web App Single-Page HTML/CSS/JS (Vercel Aesthetic, Inter Font, Solid Dark, No Glassmorphism)
HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>Melody Remote</title>
  <link rel="icon" type="image/png" href="__MELODY_LOGO_URI__">
  <link rel="apple-touch-icon" href="__MELODY_LOGO_URI__">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #000000;
      --card-bg: #0a0a0a;
      --card-sub: #111111;
      --card-border: #1f1f1f;
      --card-border-hover: #333333;
      --text-primary: #f5f5f5;
      --text-secondary: #888888;
      --text-muted: #555555;
      --accent: #ffffff;
      --accent-blue: #0070f3;
      --accent-green: #10b981;
      --accent-red: #ef4444;
      --btn-bg: #141414;
      --btn-border: #222222;
      --btn-hover: #1f1f1f;
    }
    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
      -webkit-tap-highlight-color: transparent;
      user-select: none;
    }
    body {
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      background-color: var(--bg);
      color: var(--text-primary);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 12px 14px 28px;
      overflow-x: hidden;
      letter-spacing: -0.015em;
    }
    .container {
      width: 100%;
      max-width: 440px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    /* Vercel Header */
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 8px 2px;
    }
    .brand-group {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .brand-logo-wrap {
      width: 28px;
      height: 28px;
      display: flex;
      align-items: center;
      justify-content: center;
      position: relative;
    }
    .brand-logo {
      width: 100%;
      height: 100%;
      object-fit: contain;
      filter: drop-shadow(0 0 8px rgba(39, 185, 252, 0.7));
      transition: transform 0.25s ease;
    }
    .brand-group:hover .brand-logo {
      transform: scale(1.1) rotate(10deg);
    }
    .brand-name {
      font-size: 16px;
      font-weight: 700;
      letter-spacing: -0.03em;
      color: #ffffff;
    }
    .brand-badge {
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 0.06em;
      color: #27b9fc;
      background: rgba(39, 185, 252, 0.12);
      border: 1px solid rgba(39, 185, 252, 0.35);
      padding: 2px 7px;
      border-radius: 4px;
      text-transform: uppercase;
    }
    .header-right {
      display: flex;
      align-items: center;
      gap: 7px;
    }
    .speaker-toggle {
      display: flex;
      align-items: center;
      gap: 4px;
      background: #141414;
      border: 1px solid #27272a;
      color: #ffffff;
      padding: 4px 9px;
      border-radius: 9999px;
      font-size: 11px;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
      user-select: none;
    }
    .speaker-toggle:active {
      transform: scale(0.96);
    }
    .speaker-toggle.muted {
      color: #71717a;
      background: #0a0a0a;
      border-color: #1f1f1f;
    }
    .status-pill {
      display: flex;
      align-items: center;
      gap: 6px;
      background: #0d1a12;
      border: 1px solid #144626;
      padding: 4px 10px;
      border-radius: 9999px;
      font-size: 11px;
      color: #4ade80;
      font-weight: 500;
    }
    .status-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: #22c55e;
      box-shadow: 0 0 6px #22c55e;
      animation: pulse-green 2s infinite;
    }
    @keyframes pulse-green {
      0%, 100% { opacity: 1; transform: scale(1); }
      50% { opacity: 0.4; transform: scale(0.85); }
    }

    /* Vercel Solid Cards - NO GLASSMORPHISM */
    .card {
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      position: relative;
    }
    .card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
    }
    .card-title {
      font-size: 12px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-secondary);
    }

    /* 1. TOP: LIVE SCREEN MONITOR */
    .screen-card {
      padding: 14px;
      border-color: #27272a;
    }
    .screen-header-left {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .live-badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      background: rgba(16, 185, 129, 0.15);
      border: 1px solid rgba(16, 185, 129, 0.4);
      color: #34d399;
      font-size: 10px;
      font-weight: 700;
      padding: 2px 6px;
      border-radius: 4px;
      letter-spacing: 0.04em;
    }
    .screen-controls {
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .screen-btn {
      background: var(--btn-bg);
      border: 1px solid var(--btn-border);
      color: var(--text-secondary);
      font-size: 11px;
      font-weight: 500;
      padding: 4px 9px;
      border-radius: 6px;
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 4px;
      transition: all 0.15s ease;
    }
    .screen-btn:hover, .screen-btn:active {
      color: #ffffff;
      border-color: var(--card-border-hover);
      background: var(--btn-hover);
    }
    .screen-btn.active {
      color: #ffffff;
      border-color: #3f3f46;
      background: #1e1e24;
    }
    .screen-frame {
      width: 100%;
      aspect-ratio: 16 / 9;
      background: #050505;
      border: 1px solid #1a1a1a;
      border-radius: 8px;
      overflow: hidden;
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
    }
    .screen-img {
      width: 100%;
      height: 100%;
      object-fit: contain;
      display: block;
    }
    .screen-overlay {
      position: absolute;
      bottom: 6px;
      right: 6px;
      background: rgba(0, 0, 0, 0.75);
      border: 1px solid #222222;
      color: #a1a1aa;
      font-size: 10px;
      padding: 3px 7px;
      border-radius: 4px;
      pointer-events: none;
    }

    /* Clarification Asking Card */
    .ask-card {
      background: #0d1117;
      border: 1px solid #30363d;
      padding: 12px 14px;
      border-radius: 8px;
      animation: ask-glow 2s infinite alternate;
    }
    @keyframes ask-glow {
      0% { border-color: #30363d; }
      100% { border-color: #58a6ff; }
    }
    .ask-badge {
      background: #1f6feb;
      color: #ffffff;
      font-size: 10px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 4px;
      letter-spacing: 0.05em;
      display: inline-block;
      margin-bottom: 6px;
    }
    .ask-text {
      font-size: 14px;
      font-weight: 600;
      color: #ffffff;
      line-height: 1.4;
    }

    /* Phone Speaker Speaking Card */
    .speak-card {
      background: #001226;
      border: 1px solid #0070f3;
      padding: 12px 14px;
      border-radius: 8px;
      animation: speak-glow 1.6s infinite alternate;
    }
    @keyframes speak-glow {
      0% { border-color: #0070f3; box-shadow: 0 0 8px rgba(0, 112, 243, 0.2); }
      100% { border-color: #3291ff; box-shadow: 0 0 20px rgba(0, 112, 243, 0.45); }
    }
    .speak-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 6px;
    }
    .speak-badge {
      background: #0070f3;
      color: #ffffff;
      font-size: 10px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 4px;
      letter-spacing: 0.05em;
    }
    .sound-wave {
      display: flex;
      align-items: center;
      gap: 3px;
      height: 12px;
    }
    .sound-wave span {
      width: 2.5px;
      background: #3291ff;
      border-radius: 2px;
      animation: sound-bar 1s infinite ease-in-out;
    }
    .sound-wave span:nth-child(1) { height: 5px; animation-delay: 0s; }
    .sound-wave span:nth-child(2) { height: 12px; animation-delay: 0.2s; }
    .sound-wave span:nth-child(3) { height: 8px; animation-delay: 0.4s; }
    .sound-wave span:nth-child(4) { height: 6px; animation-delay: 0.1s; }
    @keyframes sound-bar {
      0%, 100% { transform: scaleY(0.4); }
      50% { transform: scaleY(1.2); }
    }
    .speak-text {
      font-size: 13px;
      font-weight: 500;
      color: #f5f5f5;
      line-height: 1.4;
    }

    /* 2. IMMEDIATELY BELOW LIVE SCREEN: MIC VOICE HERO */
    .mic-card {
      align-items: center;
      text-align: center;
      padding: 24px 16px 18px;
      background: var(--card-bg);
      border: 1px solid #222222;
      position: relative;
      overflow: hidden;
    }
    .mic-card::before {
      content: '';
      position: absolute;
      top: -40px;
      left: 50%;
      transform: translateX(-50%);
      width: 160px;
      height: 160px;
      background: radial-gradient(circle, rgba(39, 185, 252, 0.12) 0%, transparent 70%);
      border-radius: 50%;
      pointer-events: none;
    }
    .mic-btn-wrapper {
      position: relative;
      margin-bottom: 14px;
      display: inline-block;
    }
    .mic-button {
      width: 88px;
      height: 88px;
      border-radius: 50%;
      background: radial-gradient(circle at 35% 35%, #081722 0%, #030a0e 70%, #000000 100%);
      border: 2px solid rgba(39, 185, 252, 0.35);
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      outline: none;
      transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
      box-shadow: 0 4px 20px rgba(0, 0, 0, 0.7), 0 0 20px rgba(39, 185, 252, 0.15);
    }
    .mic-button:hover {
      border-color: rgba(39, 185, 252, 0.75);
      box-shadow: 0 4px 24px rgba(0, 0, 0, 0.8), 0 0 28px rgba(39, 185, 252, 0.35);
      transform: scale(1.03);
    }
    .mic-button:active {
      transform: scale(0.95);
    }
    .mic-logo-img {
      width: 50px;
      height: 50px;
      object-fit: contain;
      filter: drop-shadow(0 0 10px rgba(39, 185, 252, 0.55));
      transition: transform 0.25s ease, filter 0.25s ease;
      pointer-events: none;
    }
    .mic-status-badge {
      position: absolute;
      bottom: -1px;
      right: -1px;
      width: 25px;
      height: 25px;
      border-radius: 50%;
      background: #111827;
      border: 1.5px solid #374151;
      display: flex;
      align-items: center;
      justify-content: center;
      color: #9ca3af;
      transition: all 0.2s ease;
      box-shadow: 0 2px 6px rgba(0,0,0,0.5);
    }
    .mic-status-badge svg {
      width: 13px;
      height: 13px;
    }
    .mic-button.listening {
      background: radial-gradient(circle at 35% 35%, #00364d 0%, #002233 70%, #00121c 100%);
      border-color: #27b9fc;
      box-shadow: 0 0 30px rgba(39, 185, 252, 0.6), 0 0 60px rgba(39, 185, 252, 0.25);
      animation: mic-listening-pulse 1.8s infinite ease-in-out;
    }
    .mic-button.listening .mic-logo-img {
      transform: scale(1.12);
      filter: drop-shadow(0 0 18px rgba(39, 185, 252, 0.95));
      animation: logo-spin-subtle 4s infinite linear;
    }
    .mic-button.listening .mic-status-badge {
      background: #27b9fc;
      border-color: #ffffff;
      color: #000000;
      box-shadow: 0 0 10px rgba(39, 185, 252, 0.8);
    }
    .mic-button.speaking-muted {
      background: radial-gradient(circle at 35% 35%, #001c3d 0%, #001126 70%, #000814 100%) !important;
      border-color: #38bdf8 !important;
      animation: mic-speak-pulse 1.4s infinite !important;
    }
    .mic-button.speaking-muted .mic-logo-img {
      filter: drop-shadow(0 0 14px rgba(56, 189, 248, 0.85));
    }
    .mic-button.speaking-muted .mic-status-badge {
      background: #0284c7;
      border-color: #38bdf8;
      color: #ffffff;
    }
    @keyframes mic-listening-pulse {
      0%, 100% { transform: scale(1); box-shadow: 0 0 25px rgba(39, 185, 252, 0.45); }
      50% { transform: scale(1.06); box-shadow: 0 0 45px rgba(39, 185, 252, 0.75), 0 0 80px rgba(39, 185, 252, 0.35); }
    }
    @keyframes logo-spin-subtle {
      0% { transform: scale(1.12) rotate(0deg); }
      50% { transform: scale(1.15) rotate(6deg); }
      100% { transform: scale(1.12) rotate(0deg); }
    }
    .mic-title {
      font-size: 15px;
      font-weight: 600;
      color: #ffffff;
      letter-spacing: -0.02em;
      margin-bottom: 4px;
    }
    .mic-transcript {
      font-size: 13px;
      color: var(--text-secondary);
      min-height: 20px;
      line-height: 1.4;
      max-width: 90%;
      word-break: break-word;
    }

    /* 3. SCROLL SECTION: COMMAND INPUT */
    .input-card {
      padding: 14px;
    }
    .input-row {
      display: flex;
      gap: 8px;
      margin-bottom: 10px;
    }
    .cmd-input {
      flex: 1;
      background: var(--card-sub);
      border: 1px solid var(--btn-border);
      border-radius: 8px;
      padding: 10px 12px;
      font-size: 14px;
      font-family: inherit;
      color: #ffffff;
      outline: none;
      transition: border-color 0.15s ease;
    }
    .cmd-input:focus {
      border-color: #555555;
    }
    .cmd-input::placeholder {
      color: var(--text-muted);
    }
    .btn-send {
      background: #ffffff;
      color: #000000;
      border: 1px solid #ffffff;
      border-radius: 8px;
      padding: 0 16px;
      font-size: 13px;
      font-weight: 600;
      font-family: inherit;
      cursor: pointer;
      transition: opacity 0.15s ease;
    }
    .btn-send:active {
      opacity: 0.85;
    }
    .chips-row {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .chip {
      background: var(--card-sub);
      border: 1px solid var(--btn-border);
      color: #a1a1aa;
      font-size: 11px;
      font-family: inherit;
      font-weight: 500;
      padding: 5px 9px;
      border-radius: 6px;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .chip:hover, .chip:active {
      color: #ffffff;
      border-color: #3f3f46;
      background: #1c1c1c;
    }

    /* 4. SCROLL SECTION: QUICK DECK */
    .deck-card {
      padding: 14px;
    }
    .deck-category {
      font-size: 10px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--text-muted);
      margin: 10px 0 6px;
    }
    .deck-category:first-of-type {
      margin-top: 0;
    }
    .grid-4 {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 6px;
    }
    .grid-3 {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 6px;
    }
    .deck-btn {
      background: var(--card-sub);
      border: 1px solid var(--btn-border);
      color: #d4d4d8;
      border-radius: 7px;
      padding: 10px 4px;
      font-size: 11px;
      font-weight: 500;
      font-family: inherit;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 4px;
      transition: all 0.15s ease;
    }
    .deck-btn:hover, .deck-btn:active {
      background: #1a1a1a;
      border-color: #3f3f46;
      color: #ffffff;
    }
    .deck-btn svg {
      width: 16px;
      height: 16px;
      stroke: currentColor;
    }

    /* 5. SCROLL SECTION: ACTIVITY FEED */
    .feed-card {
      padding: 14px;
    }
    .feed-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
      max-height: 180px;
      overflow-y: auto;
    }
    .feed-item {
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: var(--card-sub);
      border: 1px solid #1a1a1a;
      border-radius: 6px;
      padding: 8px 10px;
      font-size: 12px;
    }
    .feed-cmd {
      color: #f4f4f5;
      font-family: monospace;
      font-size: 12px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      max-width: 250px;
    }
    .feed-time {
      color: var(--text-muted);
      font-size: 10px;
      font-family: monospace;
    }

    /* Vercel Toast */
    .toast {
      position: fixed;
      bottom: 20px;
      left: 50%;
      transform: translateX(-50%) translateY(40px);
      background: #111111;
      border: 1px solid #333333;
      color: #ffffff;
      padding: 8px 16px;
      border-radius: 8px;
      font-size: 12px;
      font-weight: 500;
      opacity: 0;
      pointer-events: none;
      transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
      z-index: 100;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.8);
    }
    .toast.show {
      transform: translateX(-50%) translateY(0);
      opacity: 1;
    }
  </style>
</head>
<body>
  <div class="container">
    <!-- Header -->
    <header>
      <div class="brand-group">
        <div class="brand-logo-wrap">
          <img class="brand-logo" src="__MELODY_LOGO_URI__" alt="Melody" />
        </div>
        <span class="brand-name">Melody</span>
        <span class="brand-badge">REMOTE</span>
      </div>
      <div class="header-right">
        <button class="speaker-toggle" id="speakerToggleBtn" onclick="togglePhoneSpeaker()" title="Toggle Phone Speaker">
          <span id="speakerIcon">🔊</span>
          <span id="speakerLabel">Voice ON</span>
        </button>
        <div class="status-pill" id="statusPill">
          <span class="status-dot"></span>
          <span id="statusText">Connected</span>
        </div>
      </div>
    </header>

    <!-- 1. LIVE SCREEN (ON TOP) -->
    <div class="card screen-card">
      <div class="card-header">
        <div class="screen-header-left">
          <span class="live-badge">● LIVE SCREEN</span>
        </div>
        <div class="screen-controls">
          <button class="screen-btn active" id="autoRefreshBtn" onclick="cycleRefreshSpeed()">⚡ Realtime</button>
          <button class="screen-btn" onclick="refreshScreen()" title="Manual Refresh">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M23 4v6h-6"/><path d="M1 20v-6h6"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>
            </svg>
            Refresh
          </button>
        </div>
      </div>
      <div class="screen-frame" onclick="refreshScreen()">
        <img class="screen-img" id="screenImg" src="/api/screenshot" alt="PC Display" />
        <div class="screen-overlay" id="screenOverlay">Tap screen to update</div>
      </div>
    </div>

    <!-- ASKING BANNER (Appears when Melody asks back) -->
    <div id="askBanner" class="card ask-card" style="display: none;">
      <div><span class="ask-badge">MELODY ASKS YOU</span></div>
      <div class="ask-text" id="askText">Which Chrome profile would you like to open?</div>
    </div>

    <!-- SPEAKING BANNER (Appears when Melody speaks out of phone speaker) -->
    <div id="speakingBanner" class="card speak-card" style="display: none;">
      <div class="speak-header">
        <span class="speak-badge">🔊 MELODY SPEAKING</span>
        <div class="sound-wave">
          <span></span><span></span><span></span><span></span>
        </div>
      </div>
      <div class="speak-text" id="speakText">...</div>
    </div>

    <!-- 2. MIC HERO (IMMEDIATELY BELOW LIVE SCREEN) -->
    <div class="card mic-card">
      <div class="mic-btn-wrapper">
        <button class="mic-button" id="micBtn" onclick="toggleVoice()" aria-label="Microphone">
          <img class="mic-logo-img" src="__MELODY_LOGO_URI__" alt="Melody AI" />
          <div class="mic-status-badge" id="micStatusBadge">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
              <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>
              <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
              <line x1="12" y1="19" x2="12" y2="23"/>
              <line x1="8" y1="23" x2="16" y2="23"/>
            </svg>
          </div>
        </button>
      </div>
      <div class="mic-title" id="micLabel">Tap to Speak</div>
      <div class="mic-transcript" id="micSubtext">Ready for voice command...</div>
      <div style="display: flex; gap: 8px; justify-content: center; margin-top: 14px;">
        <button class="chip" id="micModeBtn" onclick="toggleMicMode()" style="font-size: 12px; padding: 6px 14px; font-weight: 600;">🎙️ Mode: Tap to Speak</button>
      </div>
    </div>

    <!-- 3. SCROLL DOWN: DIRECT COMMAND INPUT -->
    <div class="card input-card">
      <div class="card-header">
        <span class="card-title">Direct Command</span>
      </div>
      <div class="input-row">
        <input class="cmd-input" type="text" id="cmdInput" placeholder="e.g. open slack, close chrome tab..." onkeydown="if(event.key==='Enter')sendText()" />
        <button class="btn-send" onclick="sendText()">Send</button>
      </div>
      <div class="chips-row">
        <button class="chip" onclick="quickSend('click on chrome profile the first one')">Profile 1 (Aman)</button>
        <button class="chip" onclick="quickSend('open slack')">Open Slack</button>
        <button class="chip" onclick="quickSend('close chrome tab')">Close Chrome Tab</button>
        <button class="chip" onclick="quickSend('close this')">Close This</button>
        <button class="chip" onclick="testPhoneSpeaker()">🔊 Test Phone Voice</button>
        <button class="chip" onclick="quickSend('lock')">Lock PC</button>
      </div>
    </div>

    <!-- 4. SCROLL DOWN: QUICK CONTROLS -->
    <div class="card deck-card">
      <div class="card-header">
        <span class="card-title">Quick Controls</span>
      </div>

      <div class="deck-category">WINDOWS & TABS</div>
      <div class="grid-4">
        <button class="deck-btn" onclick="quickSend('close chrome tab')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
          Close Tab
        </button>
        <button class="deck-btn" onclick="quickSend('close this')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="9" x2="15" y2="15"/><line x1="15" y1="9" x2="9" y2="15"/></svg>
          Close Win
        </button>
        <button class="deck-btn" onclick="quickSend('minimize')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><line x1="5" y1="12" x2="19" y2="12"/></svg>
          Minimize
        </button>
        <button class="deck-btn" onclick="quickSend('switch')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="8 21 3 21 3 16"/><line x1="20" y1="4" x2="3" y2="21"/></svg>
          Switch
        </button>
      </div>

      <div class="deck-category">BROWSER & APPS</div>
      <div class="grid-4">
        <button class="deck-btn" onclick="quickSend('new tab')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
          New Tab
        </button>
        <button class="deck-btn" onclick="quickSend('refresh')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
          Refresh
        </button>
        <button class="deck-btn" onclick="quickSend('open slack')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
          Slack
        </button>
        <button class="deck-btn" onclick="quickSend('go to youtube.com')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"/></svg>
          YouTube
        </button>
      </div>

      <div class="deck-category">MEDIA & AUDIO</div>
      <div class="grid-4">
        <button class="deck-btn" onclick="quickSend('press volumedown')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/></svg>
          Vol -
        </button>
        <button class="deck-btn" onclick="quickSend('press volumeup')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>
          Vol +
        </button>
        <button class="deck-btn" onclick="quickSend('press volumemute')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><line x1="1" y1="1" x2="23" y2="23"/><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/></svg>
          Mute
        </button>
        <button class="deck-btn" onclick="quickSend('press playpause')">
          <svg viewBox="0 0 24 24" fill="none" stroke-width="2"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>
          Play/Pause
        </button>
      </div>
    </div>

    <!-- 5. SCROLL DOWN: ACTIVITY FEED -->
    <div class="card feed-card">
      <div class="card-header">
        <span class="card-title">Activity Feed</span>
      </div>
      <div class="feed-list" id="feedList">
        <div class="feed-item">
          <span class="feed-cmd">Bridge connected</span>
          <span class="feed-time">Ready</span>
        </div>
      </div>
    </div>
  </div>

  <div class="toast" id="toast">Command sent</div>

  <script>
    let autoRefreshTimer = null;
    let autoRefreshActive = true;

    function haptic() {
      if (navigator.vibrate) navigator.vibrate(25);
    }

    function showToast(msg) {
      const t = document.getElementById('toast');
      t.innerText = msg;
      t.classList.add('show');
      setTimeout(() => t.classList.remove('show'), 2000);
    }

    // --- PHONE SPEAKER (TTS) & ZERO SELF-ECHO SYSTEM ---
    let phoneSpeakerEnabled = true;
    let selectedVoice = null;
    let isMelodySpeaking = false;
    let isAudioUnlocked = false;
    let lastMelodySpeakEndTime = 0;
    const recentMelodyUtterances = [];

    function addRecentMelodyUtterance(t) {
      if (!t) return;
      recentMelodyUtterances.push({ text: t.toLowerCase().trim(), time: Date.now() });
      while (recentMelodyUtterances.length > 25) recentMelodyUtterances.shift();
    }

    // Check if an incoming transcript is an acoustic echo of Melody speaking
    function isEchoOfMelody(str) {
      if (!str) return false;
      const s = str.toLowerCase().replace(/[^a-z0-9 ]/g, '').trim();
      const now = Date.now();
      for (let i = recentMelodyUtterances.length - 1; i >= 0; i--) {
        const item = recentMelodyUtterances[i];
        if (now - item.time > 9000) continue; // within 9s
        const norm = item.text.replace(/[^a-z0-9 ]/g, '').trim();
        if (!norm) continue;
        if (s === norm) return true;
        // strip prefixes like 'opening', 'opened', 'launching', 'starting'
        const base = norm.replace(/^(opening|opened|launching|starting)\\s+/, '').trim();
        if (base && (s === base || s === 'open ' + base)) return true;
      }
      return false;
    }

    function setMicSpeakingUI(isSpeaking) {
      const btn = document.getElementById('micBtn');
      if (!btn) return;
      if (isSpeaking) {
        btn.classList.remove('listening');
        btn.classList.add('speaking-muted');
        document.getElementById('micLabel').innerText = 'Melody Speaking (Mic Paused)';
        document.getElementById('micSubtext').innerText = 'Mic will auto-resume after Melody finishes...';
      } else {
        btn.classList.remove('speaking-muted');
        if (isVoiceActive) {
          btn.classList.add('listening');
          document.getElementById('micLabel').innerText = 'Listening (Always On)...';
          document.getElementById('micSubtext').innerText = 'Speak your command now...';
        } else {
          btn.classList.remove('listening');
          document.getElementById('micLabel').innerText = 'Tap to Speak';
          document.getElementById('micSubtext').innerText = 'Ready for voice command...';
        }
      }
    }

    // Mobile Audio Unlock (bypasses iOS Safari and Android Chrome autoplay restrictions)
    function unlockAudio() {
      if (isAudioUnlocked) return;
      if ('speechSynthesis' in window) {
        try {
          const silent = new SpeechSynthesisUtterance('');
          silent.volume = 0;
          window.speechSynthesis.speak(silent);
          isAudioUnlocked = true;
        } catch (e) {}
      }
    }
    window.addEventListener('touchstart', unlockAudio, { once: true, passive: true });
    window.addEventListener('click', unlockAudio, { once: true, passive: true });

    function populateVoices() {
      if (!('speechSynthesis' in window)) return;
      const voices = window.speechSynthesis.getVoices();
      if (!voices || voices.length === 0) return;
      selectedVoice = voices.find(v => (v.name.includes('Samantha') || v.name.includes('Siri') || v.name.includes('Google') || v.name.includes('Natural')) && v.lang.startsWith('en'))
        || voices.find(v => v.lang.startsWith('en-US'))
        || voices.find(v => v.lang.startsWith('en'))
        || voices[0];
    }
    if ('speechSynthesis' in window) {
      window.speechSynthesis.onvoiceschanged = populateVoices;
      populateVoices();
    }

    function togglePhoneSpeaker() {
      haptic();
      phoneSpeakerEnabled = !phoneSpeakerEnabled;
      const btn = document.getElementById('speakerToggleBtn');
      const icon = document.getElementById('speakerIcon');
      const label = document.getElementById('speakerLabel');
      if (phoneSpeakerEnabled) {
        btn.classList.remove('muted');
        icon.innerText = '🔊';
        label.innerText = 'Voice ON';
        showToast('Phone speaker enabled');
      } else {
        btn.classList.add('muted');
        icon.innerText = '🔇';
        label.innerText = 'Muted';
        if ('speechSynthesis' in window) {
          window.speechSynthesis.cancel();
        }
        hideSpeakingBanner();
        showToast('Phone speaker muted');
      }
    }

    function showSpeakingBanner(text) {
      const banner = document.getElementById('speakingBanner');
      const speakText = document.getElementById('speakText');
      if (banner && speakText) {
        speakText.innerText = text;
        banner.style.display = 'block';
      }
    }

    function hideSpeakingBanner() {
      const banner = document.getElementById('speakingBanner');
      if (banner) {
        banner.style.display = 'none';
      }
    }

    function speakOnPhone(text) {
      if (!text || !phoneSpeakerEnabled || !('speechSynthesis' in window)) return;
      unlockAudio();

      try {
        isMelodySpeaking = true;
        lastMelodySpeakEndTime = Date.now() + 60000;
        addRecentMelodyUtterance(text);

        // In continuous mode, gently stop mic capture while TTS plays to avoid echo
        if (recognition && isVoiceActive) {
          try { recognition.stop(); } catch (e) {}
        }
        showSpeakingBanner(text);
        setMicSpeakingUI(true);

        const u = new SpeechSynthesisUtterance(text);
        if (selectedVoice) u.voice = selectedVoice;
        u.rate = 1.05;
        u.pitch = 1.0;
        u.volume = 1.0;

        u.onend = () => {
          hideSpeakingBanner();
          isMelodySpeaking = false;
          lastMelodySpeakEndTime = Date.now();
          setMicSpeakingUI(false);
          // Only auto-restart mic if user explicitly enabled continuous hands-free mode!
          if (micMode === 'continuous' && isVoiceActive) {
            setTimeout(() => {
              if (micMode === 'continuous' && isVoiceActive && !isMelodySpeaking && (Date.now() - lastMelodySpeakEndTime >= 900)) {
                try { recognition.start(); } catch (e) {}
              }
            }, 1000);
          }
        };

        u.onerror = () => {
          hideSpeakingBanner();
          isMelodySpeaking = false;
          lastMelodySpeakEndTime = Date.now();
          setMicSpeakingUI(false);
        };

        window.speechSynthesis.speak(u);
      } catch (err) {
        console.error('Phone TTS error:', err);
        isMelodySpeaking = false;
        lastMelodySpeakEndTime = Date.now();
        setMicSpeakingUI(false);
      }
    }

    function testPhoneSpeaker() {
      unlockAudio();
      speakOnPhone("Hi! I'm Melody, speaking directly through your phone's speaker.");
    }

    // --- VOICE CONTROLS: TAP-TO-SPEAK (DEFAULT) & HANDS-FREE MODES ---
    let isVoiceActive = false;
    let micMode = 'tap'; // 'tap' (default, zero chime loops) or 'continuous'
    let recognition = null;
    let pendingVoiceCommand = '';
    let pendingVoiceTimer = null;
    let lastVoiceCommand = '';
    let lastVoiceCommandTime = 0;

    function toggleMicMode() {
      haptic();
      const btn = document.getElementById('micModeBtn');
      if (micMode === 'tap') {
        micMode = 'continuous';
        if (btn) btn.innerText = '🎙️ Mode: Hands-Free (Continuous)';
        showToast('Hands-Free continuous mode enabled');
      } else {
        micMode = 'tap';
        if (btn) btn.innerText = '🎙️ Mode: Tap to Speak (Default)';
        if (isVoiceActive) {
          isVoiceActive = false;
          if (recognition) { try { recognition.stop(); } catch(e) {} }
          stopVoiceUI();
        }
        showToast('Tap to Speak mode (no recurring beeps)');
      }
    }

    function mergeVoiceTranscript(oldText, newText) {
      const oldNorm = oldText.trim().replace(/\\s+/g, ' ');
      const newNorm = newText.trim().replace(/\\s+/g, ' ');
      if (!oldNorm) return newNorm;
      if (!newNorm) return oldNorm;
      const oldLower = oldNorm.toLowerCase();
      const newLower = newNorm.toLowerCase();
      if (oldLower === newLower) return newNorm.length >= oldNorm.length ? newNorm : oldNorm;
      if (newLower.startsWith(oldLower + ' ')) return newNorm;
      if (oldLower.startsWith(newLower + ' ')) return oldNorm;

      const oldWords = oldNorm.split(' ');
      const newWords = newNorm.split(' ');
      const maxOverlap = Math.min(oldWords.length, newWords.length);
      for (let count = maxOverlap; count > 0; count--) {
        const tail = oldWords.slice(-count).join(' ').toLowerCase();
        const head = newWords.slice(0, count).join(' ').toLowerCase();
        if (tail === head) return oldWords.concat(newWords.slice(count)).join(' ');
      }
      return oldNorm + ' ' + newNorm;
    }

    function flushPendingVoiceCommand() {
      clearTimeout(pendingVoiceTimer);
      pendingVoiceTimer = null;
      const cmd = pendingVoiceCommand.trim();
      pendingVoiceCommand = '';
      if (!cmd) return;
      const key = cmd.toLowerCase().replace(/\\s+/g, ' ');
      const now = Date.now();
      if (key === lastVoiceCommand && now - lastVoiceCommandTime < 1800) {
        console.log('[mic] dropped duplicate final transcript:', cmd);
        return;
      }
      lastVoiceCommand = key;
      lastVoiceCommandTime = now;
      sendCommand(cmd, 'voice_final');
      tapSentSomething = true;
      webSpeechEmptyStreak = 0;

      if (micMode === 'tap') {
        isVoiceActive = false;
        if (recognition) { try { recognition.stop(); } catch(e) {} }
        stopVoiceUI();
        document.getElementById('micSubtext').innerText = 'Sent: "' + cmd + '"';
      } else {
        document.getElementById('micSubtext').innerText = 'Sent: "' + cmd + '" - Listening for next...';
      }
    }

    function queueVoiceCommand(cmd) {
      if (!cmd) return;
      pendingVoiceCommand = mergeVoiceTranscript(pendingVoiceCommand, cmd);
      clearTimeout(pendingVoiceTimer);
      pendingVoiceTimer = setTimeout(flushPendingVoiceCommand, 700);
      document.getElementById('micSubtext').innerText = pendingVoiceCommand;
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (SpeechRecognition) {
      recognition = new SpeechRecognition();
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = 'en-US';

      recognition.onstart = () => {
        if (!isMelodySpeaking) {
          setMicSpeakingUI(false);
        }
      };

      recognition.onresult = (e) => {
        // HARD DROP: If Melody is speaking or finished speaking within the last 1.2s, ignore all mic audio!
        if (isMelodySpeaking || (Date.now() - lastMelodySpeakEndTime < 1200)) {
          console.log('[mic] dropped speech during Melody speech/cooldown buffer');
          return;
        }

        let interim = '';
        for (let i = e.resultIndex; i < e.results.length; ++i) {
          if (e.results[i].isFinal) {
            const finalCmd = e.results[i][0].transcript.trim();
            if (finalCmd) {
              if (isEchoOfMelody(finalCmd)) {
                console.log('[mic] dropped self-echo transcript:', finalCmd);
                document.getElementById('micSubtext').innerText = '(Filtered Melody voice echo)';
                return;
              }
              queueVoiceCommand(finalCmd);
            }
          } else {
            interim += e.results[i][0].transcript;
          }
        }
        if (interim) {
          if (!isMelodySpeaking && (Date.now() - lastMelodySpeakEndTime >= 1200)) {
            document.getElementById('micSubtext').innerText = interim;
          }
        }
      };

      recognition.onerror = (e) => {
        console.warn('STT event:', e.error);
        if (micMode === 'tap') {
          isVoiceActive = false;
          stopVoiceUI();
        }
      };

      recognition.onend = () => {
        // In continuous mode only: restart mic after pause if still active
        if (micMode === 'continuous' && isVoiceActive && !isMelodySpeaking && (Date.now() - lastMelodySpeakEndTime >= 1000)) {
          setTimeout(() => {
            if (micMode === 'continuous' && isVoiceActive && !isMelodySpeaking && (Date.now() - lastMelodySpeakEndTime >= 1000)) {
              try { recognition.start(); } catch (err) {}
            }
          }, 300);
        } else {
          isVoiceActive = false;
          stopVoiceUI();
        }
      };
    }

    // --- SERVER MIC FALLBACK (shared Deepgram key): free browser STT missing/failing ---
    // Free-first routing: Web Speech costs nothing, so it stays primary. Server mic
    // engages only when browser speech is absent (iOS) or failed twice in a row.
    let serverMicStream = null, serverMicRec = null, serverMicChunks = [];
    let serverMicMime = '';
    let serverMicActive = false, serverMicBusy = false;
    let webSpeechEmptyStreak = 0, tapSentSomething = false;

    async function startServerMic() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
        showToast('Use text input (mic unavailable in this browser)');
        return;
      }
      try {
        serverMicStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (e) {
        showToast('Mic blocked — allow microphone access');
        return;
      }
      serverMicChunks = [];
      serverMicMime = (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported('audio/webm')) ? 'audio/webm' : '';
      try {
        serverMicRec = serverMicMime ? new MediaRecorder(serverMicStream, { mimeType: serverMicMime }) : new MediaRecorder(serverMicStream);
      } catch (e) {
        showToast('Recording unsupported — use text input');
        try { serverMicStream.getTracks().forEach(t => t.stop()); } catch (_) {}
        serverMicStream = null;
        return;
      }
      serverMicMime = serverMicRec.mimeType || serverMicMime;
      serverMicRec.ondataavailable = (e) => { if (e.data && e.data.size) serverMicChunks.push(e.data); };
      serverMicRec.onstop = sendServerMicAudio;
      try { serverMicRec.start(); } catch (e) {
        showToast('Mic failed to start');
        try { serverMicStream.getTracks().forEach(t => t.stop()); } catch (_) {}
        serverMicStream = null;
        return;
      }
      serverMicActive = true;
      isVoiceActive = true;
      tapSentSomething = false;
      document.getElementById('micBtn').classList.add('listening');
      document.getElementById('micLabel').innerText = 'Listening...';
      document.getElementById('micSubtext').innerText = 'Speak your command now...';
    }

    function stopServerMic(send) {
      serverMicActive = false;
      try { if (serverMicRec && serverMicRec.state !== 'inactive') serverMicRec.stop(); } catch (e) {}
      try { if (serverMicStream) serverMicStream.getTracks().forEach(t => t.stop()); } catch (e) {}
      serverMicStream = null;
      serverMicRec = null;
      if (!send) { serverMicChunks = []; serverMicBusy = false; isVoiceActive = false; stopVoiceUI(); }
    }

    async function sendServerMicAudio() {
      const chunks = serverMicChunks;
      serverMicChunks = [];
      if (!chunks.length) {
        serverMicBusy = false;
        isVoiceActive = false;
        stopVoiceUI();
        return;
      }
      serverMicBusy = true;
      document.getElementById('micSubtext').innerText = 'Transcribing...';
      try {
        const blob = new Blob(chunks, { type: serverMicMime || 'audio/webm' });
        const res = await fetch('/api/phone/transcribe', { method: 'POST', body: blob });
        const data = await res.json();
        const txt = (data && data.text || '').trim();
        if (txt) {
          tapSentSomething = true;
          webSpeechEmptyStreak = 0;
          queueVoiceCommand(txt);
        } else {
          showToast('Heard nothing — try again');
          stopVoiceUI();
        }
      } catch (e) {
        showToast('Transcription offline — try again');
        stopVoiceUI();
      } finally {
        serverMicBusy = false;
        isVoiceActive = false;
      }
    }

    function toggleVoice() {
      haptic();
      unlockAudio();
      if (serverMicBusy) { showToast('Working...'); return; }
      if (serverMicActive) { stopServerMic(true); showToast('Sent'); return; }
      tapSentSomething = false;
      if (!recognition) { startServerMic(); return; }
      if (webSpeechEmptyStreak >= 2) { webSpeechEmptyStreak = 0; startServerMic(); return; }
      if (isVoiceActive) {
        isVoiceActive = false;
        if (!tapSentSomething) webSpeechEmptyStreak++;
        try { recognition.stop(); } catch (e) {}
        stopVoiceUI();
        showToast('Mic turned off');
      } else {
        isVoiceActive = true;
        try { recognition.start(); } catch (e) {}
        document.getElementById('micBtn').classList.add('listening');
        document.getElementById('micLabel').innerText = micMode === 'tap' ? 'Listening...' : 'Listening (Always On)...';
        document.getElementById('micSubtext').innerText = 'Speak your command now...';
        showToast(micMode === 'tap' ? 'Listening... Speak command' : 'Mic stays OPEN — keep speaking!');
      }
    }

    function stopVoiceUI() {
      const btn = document.getElementById('micBtn');
      if (btn) {
        btn.classList.remove('listening');
        btn.classList.remove('speaking-muted');
      }
      document.getElementById('micLabel').innerText = 'Tap to Speak';
      document.getElementById('micSubtext').innerText = 'Ready for voice command...';
    }

    // Send Command to Melody API
    async function sendCommand(cmd, source = 'text') {
      if (!cmd || !cmd.trim()) return;
      haptic();
      unlockAudio();
      showToast('Executing: ' + cmd);
      addFeed(cmd);

      try {
        const res = await fetch('/api/command', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ command: cmd, source: source })
        });
        const data = await res.json();
        // One paced refresh is enough; continuous streaming handles later frames.
        setTimeout(instantRefresh, 250);
      } catch (err) {
        showToast('Error connecting to PC');
      }
    }

    function sendText() {
      const inp = document.getElementById('cmdInput');
      const val = inp.value.trim();
      if (val) {
        sendCommand(val, 'text');
        inp.value = '';
      }
    }

    function quickSend(cmd) {
      sendCommand(cmd, 'quick');
    }

    function addFeed(cmd) {
      const feed = document.getElementById('feedList');
      const d = new Date();
      const timeStr = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      const item = document.createElement('div');
      item.className = 'feed-item';
      item.innerHTML = `<span class="feed-cmd">${cmd}</span><span class="feed-time">${timeStr}</span>`;
      feed.insertBefore(item, feed.firstChild);
    }

    // Real-Time Adaptive Screen Streaming
    const REFRESH_MODES = [
      { label: '⚡ Fast (500ms)', delay: 500 },
      { label: '1s', delay: 1000 },
      { label: 'Realtime (150ms)', delay: 150 },
      { label: 'Off', delay: 0 }
    ];
    let modeIdx = 0;
    let isPacing = false;
    let refreshRequested = false;
    let nextFrameTimer = null;

    function cycleRefreshSpeed() {
      haptic();
      modeIdx = (modeIdx + 1) % REFRESH_MODES.length;
      const m = REFRESH_MODES[modeIdx];
      const btn = document.getElementById('autoRefreshBtn');
      btn.innerText = m.label;
      if (m.delay === 0) {
        btn.classList.remove('active');
        clearTimeout(nextFrameTimer);
      } else {
        btn.classList.add('active');
        scheduleFrame(50);
      }
    }

    function scheduleFrame(ms) {
      clearTimeout(nextFrameTimer);
      const m = REFRESH_MODES[modeIdx];
      if (m.delay === 0) return;
      nextFrameTimer = setTimeout(fetchScreenFrame, ms !== undefined ? ms : m.delay);
    }

    function fetchScreenFrame() {
      const m = REFRESH_MODES[modeIdx];
      if (m.delay === 0 || isPacing) return;
      isPacing = true;
      const img = document.getElementById('screenImg');
      const nextImg = new Image();
      const newSrc = '/api/screenshot?t=' + Date.now();
      nextImg.onload = () => {
        img.src = newSrc;
        isPacing = false;
        if (refreshRequested) {
          refreshRequested = false;
          scheduleFrame(0);
        } else {
          scheduleFrame();
        }
      };
      nextImg.onerror = () => {
        isPacing = false;
        refreshRequested = false;
        scheduleFrame(500);
      };
      nextImg.src = newSrc;
    }

    function instantRefresh() {
      if (isPacing) {
        refreshRequested = true;
        return;
      }
      fetchScreenFrame();
    }

    function refreshScreen() {
      haptic();
      instantRefresh();
    }

    // Start Realtime stream immediately on load
    scheduleFrame(100);

    // Heartbeat, Clarification Questions & Incoming Phone Speech check every 800ms
    setInterval(async () => {
      try {
        const r = await fetch('/api/status');
        if (r.ok) {
          const d = await r.json();
          document.getElementById('statusPill').style.opacity = '1';

          // Play incoming voice replies from Melody through phone speaker
          if (d.speech && Array.isArray(d.speech) && d.speech.length > 0) {
            d.speech.forEach(sp => {
              if (sp && sp.trim()) speakOnPhone(sp.trim());
            });
          }

          const banner = document.getElementById('askBanner');
          if (d.pending_question) {
            banner.style.display = 'block';
            document.getElementById('askText').innerText = d.pending_question;
            document.getElementById('micSubtext').innerText = 'Melody is waiting for your answer...';
          } else {
            banner.style.display = 'none';
          }
        }
      } catch (e) {
        document.getElementById('statusPill').style.opacity = '0.4';
      }
    }, 800);
  </script>
</body>
</html>
"""
HTML_PAGE = HTML_PAGE.replace("__MELODY_LOGO_URI__", LOGO_DATA_URI)


class MelodyRemoteHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Silence default terminal request spam
        pass

    def do_GET(self):
        url_path = self.path.split("?")[0]

        if url_path == "/" or url_path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode("utf-8"))

        elif url_path == "/logo.png" or url_path == "/favicon.ico":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(LOGO_PNG_BYTES)

        elif url_path == "/api/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            with _SPEECH_LOCK:
                # Deduplicate identical consecutive speech items
                speech_items = []
                for s in _PENDING_PHONE_SPEECH:
                    if not speech_items or s != speech_items[-1]:
                        speech_items.append(s)
                _PENDING_PHONE_SPEECH.clear()
            status = {
                "status": "online",
                "pc": socket.gethostname(),
                "ip": get_local_ip(),
                "tts": speaker.is_enabled(),
                "last_command": _LAST_COMMAND,
                "pending_question": get_pending_question(),
                "speech": speech_items,
                "time": time.strftime("%H:%M:%S"),
            }
            self.wfile.write(json.dumps(status).encode("utf-8"))

        elif url_path == "/api/screenshot":
            data, ctype = capture_screenshot()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(data)

        elif url_path == "/api/qr":
            try:
                import qrcode
                img = qrcode.make(f"http://{get_local_ip()}:{PORT}")
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(buf.getvalue())
            except Exception as e:
                self.send_response(500)
                self.end_headers()

        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        global _LAST_COMMAND
        url_path = self.path.split("?")[0]

        if url_path == "/api/phone/transcribe":
            try:
                length = int(self.headers.get("Content-Length", 0) or 0)
            except Exception:
                length = 0
            if length <= 0 or length > _DG_MAX_BYTES:
                resp = {"ok": False, "error": "empty or too large"}
            else:
                audio = self.rfile.read(length)
                ctype = (self.headers.get("Content-Type") or "audio/webm").split(";")[0].strip()
                resp = {"ok": True, "text": transcribe_phone_audio(audio, ctype)}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(resp).encode("utf-8"))
            return

        if url_path == "/api/command":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                data = json.loads(body)
                cmd = str(data.get("command", "")).strip()
                source = str(data.get("source", "voice")).strip().lower()
            except Exception:
                cmd = ""
                source = "voice"

            if cmd:
                # Server-side acoustic echo filter: reject commands that mirror Melody's recent spoken responses
                recent_speech = speaker.get_recent_utterances(within_seconds=7.0)
                cmd_lower = cmd.lower().replace("'", "").replace('"', '').strip()
                is_echo = False
                for s in recent_speech:
                    s_lower = s.lower().replace("'", "").replace('"', '').strip()
                    s_no_open = s_lower.replace("opening ", "").replace("opened ", "").replace("launching ", "").strip()
                    if cmd_lower == s_lower or cmd_lower == s_no_open or cmd_lower == f"open {s_no_open}":
                        is_echo = True
                        break

                if is_echo:
                    print(f"[phone] [echo] Dropped acoustic echo of Melody's voice: {cmd!r}")
                    resp = {"ok": True, "command": cmd, "status": "dropped_echo"}
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(resp).encode("utf-8"))
                    return

                _LAST_COMMAND = cmd
                print(f"[phone] command received: {cmd!r}")
                with _HISTORY_LOCK:
                    _COMMAND_HISTORY.insert(0, (time.strftime("%H:%M:%S"), cmd))
                    del _COMMAND_HISTORY[100:]
                status = enqueue_command(cmd, source)
                resp = {"ok": True, "command": cmd, "status": status}
            else:
                resp = {"ok": False, "error": "Empty command"}

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(resp).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()


def start_server(port=PORT):
    ip = get_local_ip()
    local_url = f"http://{ip}:{port}"

    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), MelodyRemoteHandler)
    except OSError:
        # Fallback to alternate port if 8080 is busy
        port = 8088
        local_url = f"http://{ip}:{port}"
        server = ThreadingHTTPServer(("0.0.0.0", port), MelodyRemoteHandler)

    print("[melody] creating secure public tunnel for phone (works on different Wi-Fi / 4G)...")
    public_url, tunnel_proc = start_cloudflare_tunnel(port)
    print_qr_banner(local_url, public_url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[melody] phone server stopping. Bye!")
        if tunnel_proc:
            try:
                tunnel_proc.terminate()
            except Exception:
                pass
        server.server_close()


def start_server_async(port=PORT, on_ready=None):
    """Starts the phone remote server in a background thread for GUI embedding."""
    holder = {"server": None, "tunnel_proc": None, "port": port}

    def _worker():
        nonlocal port
        ip = get_local_ip()
        local_url = f"http://{ip}:{port}"
        try:
            server = ThreadingHTTPServer(("0.0.0.0", port), MelodyRemoteHandler)
        except OSError:
            port = 8088
            holder["port"] = port
            local_url = f"http://{ip}:{port}"
            server = ThreadingHTTPServer(("0.0.0.0", port), MelodyRemoteHandler)
        holder["server"] = server

        public_url, tunnel_proc = start_cloudflare_tunnel(port)
        holder["tunnel_proc"] = tunnel_proc
        print_qr_banner(local_url, public_url)

        if on_ready:
            try:
                on_ready(local_url, public_url, port)
            except Exception:
                pass

        try:
            server.serve_forever()
        except Exception:
            pass
        finally:
            if tunnel_proc:
                try:
                    tunnel_proc.terminate()
                except Exception:
                    pass
            server.server_close()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return holder


if __name__ == "__main__":
    start_server()


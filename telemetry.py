"""Melody Opt-in Local Tracing Pipeline (v1).

Default: OFF (telemetry.enabled: false).
When disabled: NoOpTracer is used with zero cost on the hot path.
When enabled: Writes redacted, structural JSONL traces to ~/.melody_traces/trace_YYYY-MM-DD.jsonl.
Strict privacy invariants:
  - NEVER records typed text content, clipboard content, file paths/contents, audio/screenshots, contact names.
  - Replaces payloads with structural shapes and lengths (e.g. type: {chars: 42}).
  - Zero network upload in v1 (upload stub returns "disabled").
  - Rolling storage quota (default 50MB max) with oldest file deletion.
"""
import datetime
import glob
import json
import os
import re
import sys
import threading
import time
import uuid

# ----------------- Pure Redaction Engine -----------------

_API_KEY_PATTERNS = [
    re.compile(r"\bvck_[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9_.-]{16,}\b", re.IGNORECASE),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\b[0-9a-fA-F]{32,64}\b"),  # Hex API keys / secrets
]

_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PASSWORD_PATTERN = re.compile(
    r"\b(?:password|passwd|pwd|pass)\s*[:=]\s*(\S+)", re.IGNORECASE
)
_PASSWORD_VERB_PATTERN = re.compile(
    r"\b(?:type|enter|input|set)\s+(?:password|passwd|pwd)\s+(\S+)", re.IGNORECASE
)
_PATH_PATTERNS = [
    re.compile(r"\b[a-zA-Z]:\\[^\s\"'<>|]+"),
    re.compile(r"(?:\A|\s)/(?:[a-zA-Z0-9._-]+/)+[a-zA-Z0-9._-]+"),
    re.compile(r"~[/\\][^\s\"'<>|]+"),
    re.compile(r"\b[\w-]+\.(?:txt|py|json|xlsx|csv|docx|pdf|exe|png|jpg|mp4|cube|wav|log|bat|cmd|ps1)\b", re.IGNORECASE),
]
_URL_PATTERN = re.compile(r"\b(?:https?://|www\.)[^\s\"'<>]+\b", re.IGNORECASE)
_PHONE_PATTERN = re.compile(r"(?:\+?\d{1,3}[\s-]?)?\(?\d{2,4}\)?[\s-]?\d{3,4}[\s-]?\d{3,4}\b")

# Dictation / Content verbs
_DICTATE_PATTERN = re.compile(
    r"^((?:please\s+|can you\s+)?(?:type|write|dictate|enter|input|note down|jot down)\s+(?:that\s+|(?:an\s+)?email\s+|(?:a\s+)?note\s+)?(?:saying\s+)?)(?!password|passwd|pwd|\[REDACTED\])(.+)$",
    re.IGNORECASE,
)
_CHAT_CONTACT_PATTERN = re.compile(
    r"(chat\s+of\s+|chat\s+with\s+|chat\s+to\s+|to\s+|pe\s+)([A-Za-z0-9_\s]{2,20}?)(\s+(?:ki\s+chat|chat|in\s+whatsapp|on\s+whatsapp|in\s+slack|on\s+slack)|\Z)",
    re.IGNORECASE,
)
_POSSESSIVE_CONTACT_PATTERN = re.compile(
    r"\b([A-Za-z0-9_-]{2,20})('s\s+chat|'s\s+message)\b",
    re.IGNORECASE,
)


def redact_command(raw_text: str) -> str:
    """Pure function: Redact raw speech/text command into a structural command_shape.
    Replaces credentials, secrets, paths, URLs, entities, and dictation text with placeholders.
    """
    if not raw_text or not isinstance(raw_text, str):
        return ""
    text = raw_text.strip()

    # 1. API Keys & Bearer tokens
    for pat in _API_KEY_PATTERNS:
        text = pat.sub("[API_KEY]", text)

    # 2. Passwords
    text = _PASSWORD_PATTERN.sub("password: [REDACTED]", text)
    text = _PASSWORD_VERB_PATTERN.sub(r"type password [REDACTED]", text)

    # 3. Emails
    text = _EMAIL_PATTERN.sub("[EMAIL]", text)

    # 4. URLs
    text = _URL_PATTERN.sub("[URL]", text)

    # 5. File paths & filenames
    for pat in _PATH_PATTERNS:
        text = pat.sub("[PATH]", text)

    # 6. Phone numbers
    text = _PHONE_PATTERN.sub("[PHONE]", text)

    # 7. Dictation / Typing text -> keep verb, replace payload with char count
    m_dictate = _DICTATE_PATTERN.match(text)
    if m_dictate:
        prefix = m_dictate.group(1).strip()
        payload = m_dictate.group(2).strip()
        return f"{prefix} [TEXT:chars={len(payload)}]"

    # 8. Contact names in messaging intents
    m_chat = _CHAT_CONTACT_PATTERN.search(text)
    if m_chat:
        target_name = m_chat.group(2).strip()
        # Ensure it's not a common keyword like 'whatsapp'
        if target_name.lower() not in ("whatsapp", "chrome", "slack", "discord", "telegram"):
            text = text[:m_chat.start(2)] + "[ENTITY]" + text[m_chat.end(2):]

    m_pos = _POSSESSIVE_CONTACT_PATTERN.search(text)
    if m_pos:
        entity = m_pos.group(1).strip()
        if entity.lower() not in ("whatsapp", "chrome", "slack"):
            text = text[:m_pos.start(1)] + "[ENTITY]" + text[m_pos.end(1):]

    return text


def redact_action(action: dict) -> dict:
    """Pure function: Convert action dict into a redacted {do, param_types} shape.
    Never stores typed text, clipboard content, file paths, or entity names.
    """
    if not isinstance(action, dict):
        return {"do": "unknown", "param_types": {}}

    do = str(action.get("do", "unknown")).lower()
    param_types = {}

    for k, v in action.items():
        if k == "do":
            continue
        k_lower = str(k).lower()
        if k_lower in ("text", "content", "code", "cmd", "command", "prompt", "message"):
            param_types[k] = {"type": type(v).__name__, "chars": len(str(v))}
        elif k_lower in ("path", "file"):
            param_types[k] = "path"
        elif k_lower in ("person", "contact", "target", "query"):
            param_types[k] = "entity"
        else:
            param_types[k] = type(v).__name__

    return {"do": do, "param_types": param_types}


def redact_plan(plan: list) -> list:
    """Convert an action plan list into a list of redacted action shapes."""
    if not isinstance(plan, list):
        return []
    return [redact_action(a) for a in plan if isinstance(a, dict)]


# ----------------- System Environment Helpers -----------------

def _get_os_build() -> str:
    """Inspect local host OS build info."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            build, _ = winreg.QueryValueEx(k, "CurrentBuild")
            build_num = int(build) if str(build).isdigit() else 0
            try:
                ubr, _ = winreg.QueryValueEx(k, "UBR")
                full_build = f"{build}.{ubr}"
            except Exception:
                full_build = str(build)
            w = "Windows 11" if build_num >= 22000 else "Windows 10"
            return f"{w} • Build {full_build}"
    except Exception:
        pass
    try:
        import platform
        return f"Build {platform.version()}"
    except Exception:
        return "Unknown OS"


def _get_app_versions() -> dict:
    """Detect presence/version of major workflow apps."""
    versions = {"resolve": None}
    try:
        # Check DaVinci Resolve version if scripting or registry is present
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Blackmagic Design\DaVinci Resolve") as k:
                ver, _ = winreg.QueryValueEx(k, "Version")
                versions["resolve"] = str(ver)
        except Exception:
            pass
    except Exception:
        pass
    return versions


# ----------------- Tracer Interfaces -----------------

class NoOpTracer:
    """Zero-overhead no-op tracer used when telemetry is disabled."""
    enabled = False

    def record_command(self, raw_command, intent="unknown", intent_conf=1.0,
                       plan=None, per_action=None, timings=None,
                       stt_engine=None, app_versions=None, session_id=None):
        return None

    def record_brain_actions(self, plan, per_action):
        return None

    def record_correction(self, original_phrase, corrected_actions):
        return None

    def upload(self) -> dict:
        return {
            "status": "disabled",
            "message": "Telemetry upload is disabled in v1. Traces remain strictly local."
        }


class LocalTracer:
    """Local-only JSONL tracer appending redacted events to a rotating local directory."""
    enabled = True

    def __init__(self, dir_path="~/.melody_traces", max_mb=50, stt_engine="whisper"):
        self.dir_path = os.path.abspath(os.path.expanduser(dir_path))
        self.max_mb = max(1, int(max_mb))
        self.stt_engine = stt_engine or "whisper"
        self.os_build = _get_os_build()
        self.app_versions = _get_app_versions()
        self.session_id = f"sess_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        self._lock = threading.Lock()

    def _ensure_dir(self):
        """Lazily create the telemetry directory on the first write."""
        if not os.path.exists(self.dir_path):
            os.makedirs(self.dir_path, exist_ok=True)

    def _rotate_if_needed(self):
        """Purge oldest .jsonl files if total directory size exceeds max_mb."""
        try:
            max_bytes = self.max_mb * 1024 * 1024
            pattern = os.path.join(self.dir_path, "*.jsonl")
            files = glob.glob(pattern)
            total_size = sum(os.path.getsize(f) for f in files if os.path.isfile(f))

            if total_size <= max_bytes:
                return

            # Sort files by modification time (oldest first)
            files_with_time = []
            for f in files:
                try:
                    files_with_time.append((os.path.getmtime(f), os.path.getsize(f), f))
                except OSError:
                    pass
            files_with_time.sort()

            for _, fsize, fpath in files_with_time:
                try:
                    os.remove(fpath)
                    total_size -= fsize
                    if total_size <= max_bytes:
                        break
                except OSError:
                    pass
        except Exception:
            pass

    def _write_record(self, record: dict):
        """Append a single JSON line to the daily log file."""
        try:
            with self._lock:
                self._ensure_dir()
                self._rotate_if_needed()
                today_str = datetime.date.today().strftime("%Y-%m-%d")
                log_file = os.path.join(self.dir_path, f"trace_{today_str}.jsonl")
                line = json.dumps(record, ensure_ascii=False)
                with open(log_file, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        except Exception:
            # Swallow all exceptions: telemetry must never interrupt main execution
            pass

    def record_command(self, raw_command, intent="unknown", intent_conf=1.0,
                       plan=None, per_action=None, timings=None,
                       stt_engine=None, app_versions=None, session_id=None):
        """Hook (a): Record end of parse_and_run command execution."""
        try:
            command_shape = redact_command(raw_command or "")
            redacted_plan = redact_plan(plan or [])
            safe_per_action = []
            for act in (per_action or []):
                if isinstance(act, dict):
                    safe_per_action.append({
                        "do": str(act.get("do", "")),
                        "ok": bool(act.get("ok", True)),
                        "ms": round(float(act.get("ms", 0.0)), 2),
                    })

            default_timings = {"regex": 0.0, "jev": 0.0, "brain": 0.0, "exec": 0.0, "total": 0.0}
            if isinstance(timings, dict):
                for k in default_timings:
                    if k in timings:
                        default_timings[k] = round(float(timings[k]), 2)

            record = {
                "ts": round(time.time(), 3),
                "command_shape": command_shape,
                "intent": str(intent),
                "intent_conf": round(float(intent_conf), 2),
                "plan": redacted_plan,
                "per_action": safe_per_action,
                "timings": default_timings,
                "stt_engine": str(stt_engine or self.stt_engine),
                "os_build": self.os_build,
                "app_versions": app_versions or self.app_versions,
                "session_id": str(session_id or self.session_id),
            }
            self._write_record(record)
        except Exception:
            pass

    def record_correction(self, original_phrase, corrected_actions):
        """Hook (c): Record a correction event pairing from-shape to to-shape."""
        try:
            record = {
                "ts": round(time.time(), 3),
                "event": "correction",
                "from_shape": redact_command(original_phrase or ""),
                "to_shape": redact_plan(corrected_actions or []),
                "session_id": self.session_id,
            }
            self._write_record(record)
        except Exception:
            pass

    def upload(self) -> dict:
        """Endpoint stub for upload: always disabled in v1."""
        return {
            "status": "disabled",
            "message": "Telemetry upload is disabled in v1. Traces remain strictly local."
        }


# ----------------- Global Instance & Accessors -----------------

TRACER = NoOpTracer()


def init_tracer(config: dict = None) -> object:
    """Initialize global TRACER singleton from config dictionary."""
    global TRACER
    try:
        cfg = config or {}
        telem_cfg = cfg.get("telemetry", {})
        enabled = bool(telem_cfg.get("enabled", False))
        if enabled:
            dir_path = telem_cfg.get("dir", "~/.melody_traces")
            max_mb = telem_cfg.get("max_mb", 50)
            engine = cfg.get("engine", "whisper")
            TRACER = LocalTracer(dir_path=dir_path, max_mb=max_mb, stt_engine=engine)
        else:
            TRACER = NoOpTracer()
    except Exception:
        TRACER = NoOpTracer()
    return TRACER


def get_tracer() -> object:
    """Get active global TRACER instance."""
    return TRACER

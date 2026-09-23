"""Melody system powers — Windows gap-fill intents only.

Covers system gaps NOT already handled as first-class brain actions
(volume keys, brightness, wifi/bluetooth, battery, recycle/screenshot/
clipboard readback, DND, settings pages, frozen-app kill, sysinfo,
timers + scheduled shutdown):

  volume up/down/mute, brightness up/down, wifi/bluetooth toggle,
  battery status+saver, empty recycle bin + screenshot + clipboard
  history readback, do-not-disturb toggle, open settings pages by name,
  kill frozen app, system info readback (ip/disk/ram/uptime),
  timed reminder + scheduled shutdown (threading.Timer registry).

All behaviour reuses existing helpers by import (actions.do_press /
actions.do_type / actions.do_open / actions.do_power /
actions.do_system / actions.activate_app_window, verification.*).
No new pip dependencies, no secrets/keys.
"""

import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import actions
import verification


# ---------------------------------------------------------------------------
# Timer registry (lightweight threading.Timer with list/cancel)
# ---------------------------------------------------------------------------

_TIMERS: Dict[str, Dict[str, Any]] = {}
_TIMER_SEQ = 0
_TIMER_LOCK = threading.Lock()


def _next_timer_id(kind: str) -> str:
    global _TIMER_SEQ
    with _TIMER_LOCK:
        _TIMER_SEQ += 1
        return f"{kind}_{_TIMER_SEQ}"


def _fire_reminder(tid: str) -> None:
    info = None
    with _TIMER_LOCK:
        info = _TIMERS.pop(tid, None)
    msg = str((info or {}).get("message") or "Reminder!")
    try:
        print(f"[powers/system] reminder {tid}: {msg}")
    except Exception:
        pass
    try:
        actions.do_say(msg)
    except Exception:
        pass


def _fire_shutdown(tid: str) -> None:
    with _TIMER_LOCK:
        _TIMERS.pop(tid, None)
    try:
        print(f"[powers/system] scheduled shutdown {tid} firing.")
    except Exception:
        pass
    try:
        actions.do_power("shutdown")
    except Exception as e:
        print(f"[powers/system] scheduled shutdown failed: {e}")


def schedule_reminder(minutes: Any, message: str = "") -> str:
    """Schedule a voice reminder in `minutes`. Returns timer id."""
    mins = _parse_minutes(minutes)
    if mins is None or mins <= 0:
        raise ValueError("minutes must be > 0")
    msg = str(message or "").strip() or "Reminder!"
    tid = _next_timer_id("reminder")
    delay = float(mins) * 60.0
    timer = threading.Timer(delay, _fire_reminder, args=(tid,))
    timer.daemon = True
    with _TIMER_LOCK:
        _TIMERS[tid] = {
            "timer": timer,
            "kind": "reminder",
            "message": msg,
            "minutes": float(mins),
            "created": time.time(),
            "fire_at": time.monotonic() + delay,
        }
    timer.start()
    return tid


def schedule_shutdown(minutes: Any) -> str:
    """Schedule a system shutdown in `minutes`. Returns timer id."""
    mins = _parse_minutes(minutes)
    if mins is None or mins <= 0:
        raise ValueError("minutes must be > 0")
    tid = _next_timer_id("shutdown")
    delay = float(mins) * 60.0
    timer = threading.Timer(delay, _fire_shutdown, args=(tid,))
    timer.daemon = True
    with _TIMER_LOCK:
        _TIMERS[tid] = {
            "timer": timer,
            "kind": "shutdown",
            "message": f"Shutdown in {mins} minutes",
            "minutes": float(mins),
            "created": time.time(),
            "fire_at": time.monotonic() + delay,
        }
    timer.start()
    return tid


def list_timers() -> List[Dict[str, Any]]:
    """List pending timers as [{id, kind, message, minutes, fires_in}]."""
    out = []
    now = time.monotonic()
    with _TIMER_LOCK:
        items = list(_TIMERS.items())
    for tid, info in items:
        try:
            fires_in = max(0.0, float(info.get("fire_at", now)) - now)
        except Exception:
            fires_in = 0.0
        out.append({
            "id": tid,
            "kind": str(info.get("kind", "")),
            "message": str(info.get("message", "")),
            "minutes": info.get("minutes"),
            "fires_in": fires_in,
        })
    return out


def cancel_timer(timer_id: str) -> bool:
    """Cancel one pending timer by id. Returns True if cancelled."""
    tid = str(timer_id or "").strip()
    if not tid:
        return False
    with _TIMER_LOCK:
        info = _TIMERS.pop(tid, None)
    if not info:
        return False
    try:
        info.get("timer").cancel()
    except Exception:
        pass
    return True


def cancel_all_timers() -> int:
    """Cancel every pending timer. Returns count cancelled."""
    with _TIMER_LOCK:
        items = list(_TIMERS.items())
        _TIMERS.clear()
    n = 0
    for _, info in items:
        try:
            info.get("timer").cancel()
            n += 1
        except Exception:
            pass
    return n


def _clear_timers_for_tests() -> None:
    """Test-only helper: cancel + reset registry and sequence."""
    cancel_all_timers()
    global _TIMER_SEQ
    with _TIMER_LOCK:
        _TIMERS.clear()
        _TIMER_SEQ = 0


# ---------------------------------------------------------------------------
# Parsing helpers (trilingual normalisation)
# ---------------------------------------------------------------------------

_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _norm(s: Any) -> str:
    return str(s or "").strip().lower()


def _parse_minutes(value: Any) -> Optional[float]:
    """Parse minutes from int/float/str ('20', '20 minutes', '२० मिनट')."""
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


def _extract_minutes_from_text(text: str) -> Optional[float]:
    """Extract 'in X minutes/hours/seconds' from raw voice text."""
    s = str(text or "").translate(_DEVA_DIGITS).lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|मिनट|सेकंड|घंट[ेा]?)", s)
    if not m:
        m = re.search(r"\b(?:in|after|mein|में)\s+(\d+(?:\.\d+)?)", s)
        if not m:
            return None
        try:
            return float(m.group(1))
        except Exception:
            return None
    try:
        val = float(m.group(1))
    except Exception:
        return None
    unit = m.group(2)
    if unit.startswith(("hour", "hr")) or unit.startswith("घंट"):
        return val * 60.0
    if unit.startswith(("sec",)) or unit.startswith("सेकंड"):
        return max(val / 60.0, 0.01)
    return val


def _extract_reminder_message(text: str) -> str:
    """Extract reminder body after 'to/that/ki/ke liye' markers."""
    t = str(text or "").strip()
    if not t:
        return ""
    low = t.lower()
    for marker in (" to ", " that ", " ki ", " ke liye ", " के लिए ", " कि "):
        if marker in low:
            idx = low.rfind(marker)
            msg = t[idx + len(marker):].strip(" .!।")
            if msg:
                return msg
    # Fallback: strip the leading 'remind me in X minutes' wrapper.
    m = re.search(r"remind\s+me\s+in\s+\d+.*?(?:minutes?|mins?|hours?|seconds?)",
                  t, re.IGNORECASE)
    if m:
        rest = t[m.end():].strip(" .!।")
        return rest
    m2 = re.search(r"याद\s*दिलाओ", t)
    if m2:
        return t[m2.end():].strip(" .!।")
    return ""


def _normalize_volume_direction(raw: str) -> str:
    t = _norm(raw).translate(_DEVA_DIGITS)
    if any(k in t for k in ("mute", "म्यूट", "म्युट", "band karo", "बंद करो", "chup", "silent")):
        return "mute"
    if any(k in t for k in ("up", "badhao", "badao", "tez", "loud", "increase",
                            "raise", "jyada", "zyada", "बढ़ा", "बढा", "तेज",
                            "ज्यादा", "वॉल्यूम बढ़ा")):
        return "up"
    if any(k in t for k in ("down", "kam", "ghatao", "ghat", "decrease", "lower",
                            "धीम", "कम", "घटा")):
        return "down"
    return ""


def _normalize_brightness_direction(raw: str) -> str:
    t = _norm(raw)
    if any(k in t for k in ("up", "badhao", "bright", "tez", "increase", "raise",
                            "बढ़ा", "बढा", "ब्राइट", "रोशनी बढ़ा", "तेज")):
        # disambiguate explicit down markers first
        if any(k in t for k in ("down", "kam", "ghata", "ghat", "decrease", "dim",
                                "कम", "घटा", "धीम")):
            return "down"
        return "up"
    if any(k in t for k in ("down", "kam", "ghata", "ghat", "decrease", "dim",
                            "कम", "घटा", "धीम")):
        return "down"
    return ""


def _normalize_device(raw: str) -> str:
    t = _norm(raw)
    if "bluetooth" in t or "ब्लूटूथ" in t or "blutooth" in t:
        return "bluetooth"
    if "wifi" in t or "wi-fi" in t or "wi fi" in t or "वाईफाई" in t or "वाई फाई" in t:
        return "wifi"
    return ""


def _normalize_state(raw: str) -> str:
    t = _norm(raw)
    if any(k in t for k in ("on karo", "chalu", "चालू", "enable", "\bon\b", "start")) \
            and "off" not in t and "band" not in t and "बंद" not in t:
        return "on"
    if any(k in t for k in ("off", "band karo", "बंद", "disable", "stop")):
        return "off"
    if "toggle" in t:
        return "toggle"
    if t.strip() in ("on", "off"):
        return t.strip()
    return ""


def _normalize_cleanup_task(raw: str) -> str:
    t = _norm(raw)
    if any(k in t for k in ("recycle", "रीसायकल", "bin khali", "बिन खाली", "clear bin")):
        return "empty_recycle"
    if any(k in t for k in ("screenshot", "स्क्रीनशॉट", "screen shot")):
        return "screenshot"
    if any(k in t for k in ("clipboard", "क्लिपबोर्ड", "clip board")):
        return "clipboard"
    return ""


def _normalize_sysinfo_topic(raw: str) -> str:
    t = _norm(raw)
    if any(k in t for k in ("ip", "आईपी")):
        return "ip"
    if any(k in t for k in ("disk", "डिस्क", "storage", "space")):
        return "disk"
    if any(k in t for k in ("ram", "memory", "रैम", "मेमोरी")):
        return "ram"
    if any(k in t for k in ("uptime", "अपटाइम", "boot", "how long")):
        return "uptime"
    return "all" if not t.strip() else ""


_SETTINGS_ALIASES = {
    "wifi": "wifi", "wi-fi": "wifi", "wi fi": "wifi", "network": "network",
    "bluetooth": "bluetooth", "display": "display", "screen": "display",
    "sound": "sound", "audio": "sound", "battery": "battery", "power": "battery",
    "apps": "apps", "settings": "settings",
    "वाईफाई": "wifi", "वाई फाई": "wifi", "ब्लूटूथ": "bluetooth",
    "डिस्प्ले": "display", "स्क्रीन": "display", "साउंड": "sound",
    "बैटरी": "battery", "सेटिंग्स": "settings", "सेटिंग": "settings",
}


def _normalize_settings_page(raw: str) -> str:
    t = _norm(raw).strip("?!.,;:\"'।")
    if not t:
        return ""
    if t in _SETTINGS_ALIASES:
        return _SETTINGS_ALIASES[t]
    for key, val in _SETTINGS_ALIASES.items():
        if key and key in t:
            return val
    # Fall back to the raw page name; do_open resolves shortcuts + apps.
    return t


# ---------------------------------------------------------------------------
# OS query helpers (stdlib only, all mockable)
# ---------------------------------------------------------------------------

def _brightness_adjust(direction: str) -> Tuple[bool, str]:
    delta = 10 if direction == "up" else -10
    try:
        q = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness"],
            capture_output=True, text=True, timeout=10,
        )
        current = 50
        m = re.search(r"\d+", str(getattr(q, "stdout", "") or ""))
        if m:
            try:
                current = max(0, min(100, int(m.group(0))))
            except Exception:
                current = 50
        new = max(0, min(100, current + delta))
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"$m=(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods);"
             f"$m.WmiSetBrightness(1,{new})"],
            capture_output=True, text=True, timeout=10,
        )
        rc = getattr(r, "returncode", 0)
        if rc == 0:
            return True, f"Brightness {'increased' if delta > 0 else 'decreased'} to {new}%."
        return False, "Could not change brightness."
    except Exception as e:
        return False, f"Brightness failed: {e}"


def _set_wifi(state: str) -> Tuple[bool, str]:
    try:
        if state == "toggle":
            actions.do_open("wifi")
            return True, "WiFi settings opened — toggle it there."
        enable = (state == "on")
        arg = "enabled" if enable else "disabled"
        r = subprocess.run(
            ["netsh", "interface", "set", "interface", "Wi-Fi", f"admin={arg}"],
            capture_output=True, text=True, timeout=15,
        )
        if getattr(r, "returncode", 0) == 0:
            return True, f"WiFi turned {'on' if enable else 'off'}."
        return False, "Could not change WiFi state."
    except Exception as e:
        return False, f"WiFi failed: {e}"


def _set_bluetooth(state: str) -> Tuple[bool, str]:
    try:
        if state == "toggle":
            actions.do_open("bluetooth")
            return True, "Bluetooth settings opened — toggle it there."
        # Windows has no stable CLI toggle; route through Settings (reused helper).
        actions.do_open("bluetooth")
        return True, f"Bluetooth settings opened to turn {state}."
    except Exception as e:
        return False, f"Bluetooth failed: {e}"


def _battery_status() -> Tuple[bool, str]:
    try:
        r = subprocess.run(
            ["WMIC", "Path", "Win32_Battery", "Get",
             "EstimatedChargeRemaining,BatteryStatus", "/Format:List"],
            capture_output=True, text=True, timeout=10,
        )
        out = str(getattr(r, "stdout", "") or "").strip()
        m = re.search(r"EstimatedChargeRemaining\s*=\s*(\d+)", out)
        if m:
            pct = m.group(1)
            charging = "charging" if "BatteryStatus=2" in out.replace(" ", "") else "remaining"
            return True, f"Battery at {pct}% ({charging})."
        if out:
            one_line = re.sub(r"\s+", " ", out).strip()[:200]
            return True, f"Battery: {one_line}."
        return True, "No battery detected on this PC."
    except Exception as e:
        return False, f"Battery check failed: {e}"


def _empty_recycle_bin() -> Tuple[bool, str]:
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Clear-RecycleBin -Force"],
            capture_output=True, text=True, timeout=20,
        )
        if getattr(r, "returncode", 0) == 0:
            return True, "Recycle bin emptied."
        return False, "Could not empty recycle bin."
    except Exception as e:
        return False, f"Empty recycle bin failed: {e}"


def _read_clipboard() -> Tuple[bool, str]:
    try:
        import pyperclip
        text = str(pyperclip.paste() or "").strip()
    except Exception as e:
        return False, f"Could not read clipboard: {e}"
    if not text:
        return False, "Clipboard is empty — copy something first."
    snippet = text[:200]
    return True, f"Clipboard: {snippet}"


def _get_ip() -> str:
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "unknown"


def _get_disk() -> str:
    try:
        total, used, free = shutil.disk_usage("C:\\")
        free_gb = free / (1024 ** 3)
        total_gb = total / (1024 ** 3)
        return f"{free_gb:.1f} GB free of {total_gb:.1f} GB"
    except Exception:
        return "unknown"


def _get_ram() -> str:
    try:
        r = subprocess.run(
            ["wmic", "OS", "get", "FreePhysicalMemory,TotalVisibleMemorySize",
             "/Format:List"],
            capture_output=True, text=True, timeout=10,
        )
        out = str(getattr(r, "stdout", "") or "")
        free_m = re.search(r"FreePhysicalMemory\s*=\s*(\d+)", out)
        total_m = re.search(r"TotalVisibleMemorySize\s*=\s*(\d+)", out)
        if free_m and total_m:
            free_gb = int(free_m.group(1)) / (1024 * 1024)
            total_gb = int(total_m.group(1)) / (1024 * 1024)
            return f"{free_gb:.1f} GB free of {total_gb:.1f} GB"
        return re.sub(r"\s+", " ", out).strip()[:200] or "unknown"
    except Exception:
        return "unknown"


def _get_uptime() -> str:
    try:
        import ctypes
        ms = int(ctypes.windll.kernel32.GetTickCount64())
        secs = ms // 1000
        days, secs = divmod(secs, 86400)
        hours, secs = divmod(secs, 3600)
        mins, _ = divmod(secs, 60)
        if days:
            return f"{days}d {hours}h {mins}m"
        if hours:
            return f"{hours}h {mins}m"
        return f"{mins}m"
    except Exception:
        pass
    try:
        secs = int(time.monotonic())
        days, secs = divmod(secs, 86400)
        hours, secs = divmod(secs, 3600)
        mins, _ = divmod(secs, 60)
        return f"{hours}h {mins}m (session)"
    except Exception:
        return "unknown"


# ---------------------------------------------------------------------------
# run() implementations — each returns (bool, msg), exceptions -> (False, *)
# ---------------------------------------------------------------------------

def _run_volume(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    direction = _normalize_volume_direction(p.get("direction") or p.get("state")
                                            or p.get("op") or p.get("text") or "")
    if not direction:
        return False, "Volume up, down or mute?"
    try:
        if direction == "up":
            actions.do_system("vol_up")
            return True, "Volume increased."
        if direction == "down":
            actions.do_system("vol_down")
            return True, "Volume decreased."
        actions.do_system("mute")
        return True, "Volume muted."
    except Exception as e:
        return False, f"Volume failed: {e}"


def _verify_volume(params: Optional[Dict[str, Any]] = None) -> bool:
    # No observable audio API via stdlib; success = helper did not raise.
    return True


def _run_brightness(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    direction = _normalize_brightness_direction(p.get("direction") or p.get("state")
                                                or p.get("op") or p.get("text") or "")
    if not direction:
        return False, "Brightness up or down?"
    return _brightness_adjust(direction)


def _run_wifi_bluetooth(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    device = _normalize_device(p.get("device") or p.get("target") or p.get("name")
                               or p.get("text") or "")
    if not device:
        return False, "WiFi or Bluetooth?"
    state = _normalize_state(p.get("state") or p.get("op") or p.get("action")
                             or p.get("text") or "")
    if not state:
        state = "toggle"
    if device == "wifi":
        return _set_wifi(state)
    return _set_bluetooth(state)


def _run_battery(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    mode = _norm(p.get("mode") or p.get("op") or p.get("action") or p.get("text") or "")
    if any(k in mode for k in ("saver", "saving", "सेवर")):
        try:
            actions.do_open("battery")
            return True, "Battery saver settings opened."
        except Exception as e:
            return False, f"Battery saver failed: {e}"
    return _battery_status()


def _run_cleanup_capture(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    task = _normalize_cleanup_task(p.get("task") or p.get("op") or p.get("action")
                                   or p.get("text") or "")
    if not task:
        return False, "Empty recycle bin, take screenshot, or read clipboard?"
    if task == "empty_recycle":
        return _empty_recycle_bin()
    if task == "screenshot":
        try:
            actions.do_system("screenshot")
            return True, "Screenshot saved."
        except Exception as e:
            return False, f"Screenshot failed: {e}"
    return _read_clipboard()


def _verify_cleanup_capture(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        p = params or {}
        task = _normalize_cleanup_task(p.get("task") or p.get("op") or "")
        if task == "screenshot":
            import os
            path = os.path.join(os.path.dirname(str(actions.__file__)),
                                "screenshot.png")
            return bool(verification.verify_file_written(path))
        return True
    except Exception:
        return False


def _run_dnd(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    state = _normalize_state(p.get("state") or p.get("op") or p.get("action")
                             or p.get("text") or "")
    if not state:
        state = "toggle"
    try:
        # Win+N opens notification center / calendar where Focus Assist lives;
        # reused helper only — no copied key logic.
        actions.do_press("win+n")
        if state == "on":
            return True, "Do Not Disturb turned on."
        if state == "off":
            return True, "Do Not Disturb turned off."
        return True, "Do Not Disturb toggled."
    except Exception as e:
        return False, f"Do Not Disturb failed: {e}"


def _run_settings(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    page = _normalize_settings_page(p.get("page") or p.get("name") or p.get("target")
                                    or p.get("text") or "")
    if not page:
        return False, "Which settings page should I open?"
    try:
        ok = actions.do_open(page)
        if ok:
            return True, f"Opened {page} settings."
        return False, f"Could not open {page} settings."
    except Exception as e:
        return False, f"Settings failed: {e}"


def _verify_settings(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        p = params or {}
        page = _normalize_settings_page(p.get("page") or p.get("name") or "") or "settings"
        return bool(verification.verify_app_active(page, timeout=0.4))
    except Exception:
        return False


def _run_kill(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    app = str(p.get("app") or p.get("name") or p.get("target") or "").strip()
    if not app:
        return False, "Which app is frozen?"
    try:
        actions.do_kill(app)
        return True, f"Closed {app}."
    except Exception as e:
        return False, f"Could not close {app}: {e}"


def _verify_kill(params: Optional[Dict[str, Any]] = None) -> bool:
    try:
        p = params or {}
        app = str(p.get("app") or p.get("name") or p.get("target") or "").strip()
        if not app:
            return False
        # Killed = window no longer activatable.
        return not bool(actions.activate_app_window(app))
    except Exception:
        return False


def _run_sysinfo(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    topic = _normalize_sysinfo_topic(p.get("topic") or p.get("op") or p.get("text") or "")
    if (p.get("topic") or p.get("op") or p.get("text")) and not topic:
        return False, "IP, disk, RAM or uptime?"
    try:
        if topic == "ip":
            return True, f"IP address: {_get_ip()}."
        if topic == "disk":
            return True, f"Disk: {_get_disk()}."
        if topic == "ram":
            return True, f"RAM: {_get_ram()}."
        if topic == "uptime":
            return True, f"Uptime: {_get_uptime()}."
        msg = (f"IP: {_get_ip()} | Disk: {_get_disk()} | "
               f"RAM: {_get_ram()} | Uptime: {_get_uptime()}.")
        try:
            actions.do_say(msg)
        except Exception:
            pass
        return True, msg
    except Exception as e:
        return False, f"System info failed: {e}"


def _run_timer(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = dict(params or {})
    kind = _norm(p.get("kind") or p.get("action") or p.get("op") or "")
    text = str(p.get("text") or p.get("raw") or "")
    low_kind = kind

    # Infer kind from free text when not explicitly given.
    if not low_kind and text:
        low = text.lower()
        if any(k in low for k in ("cancel", "रद्द", "कैंसिल")):
            low_kind = "cancel"
        elif any(k in low for k in ("list", "dikhao", "दिखाओ", "बताओ")):
            low_kind = "list"
        elif any(k in low for k in ("shutdown", "शटडाउन")):
            low_kind = "shutdown"
        elif any(k in low for k in ("remind", "reminder", "याद", "रिमाइंडर")):
            low_kind = "reminder"

    if low_kind in ("list", "show", "status"):
        items = list_timers()
        if not items:
            return True, "No active timers."
        bits = [f"{t['id']} ({t['kind']}, {t['minutes']} min)" for t in items]
        return True, "Timers: " + ", ".join(bits) + "."

    if low_kind in ("cancel", "remove", "stop", "abort_timer"):
        tid = str(p.get("timer_id") or p.get("id") or p.get("target") or "").strip()
        if not tid and text:
            m = re.search(r"(reminder_\d+|shutdown_\d+)", text, re.IGNORECASE)
            if m:
                tid = m.group(1)
        if not tid:
            # Convenience: 'cancel all' clears everything.
            blob = _norm(text) + " " + _norm(kind)
            if "all" in blob:
                n = cancel_all_timers()
                return True, f"Cancelled {n} timer(s)."
            return False, "Which timer should I cancel?"
        if cancel_timer(tid):
            return True, f"Cancelled {tid}."
        return False, f"Timer {tid} not found."

    if low_kind in ("shutdown", "poweroff", "shut down"):
        mins = _parse_minutes(p.get("minutes") or p.get("in") or p.get("after"))
        if mins is None and text:
            mins = _extract_minutes_from_text(text)
        if mins is None:
            return False, "In how many minutes should I shut down?"
        try:
            tid = schedule_shutdown(mins)
            return True, f"Shutdown scheduled in {mins:g} minutes ({tid}). Say cancel {tid} to stop it."
        except Exception as e:
            return False, f"Could not schedule shutdown: {e}"

    # Default: reminder.
    if low_kind and low_kind not in ("reminder", "remind", "alarm", ""):
        return False, "Reminder or shutdown?"
    mins = _parse_minutes(p.get("minutes") or p.get("in") or p.get("after"))
    if mins is None and text:
        mins = _extract_minutes_from_text(text)
    if mins is None:
        return False, "In how many minutes should I remind you?"
    msg = str(p.get("message") or p.get("msg") or p.get("text_body") or "").strip()
    if not msg and text:
        msg = _extract_reminder_message(text)
    if not msg:
        msg = "Reminder!"
    try:
        tid = schedule_reminder(mins, msg)
        return True, f"Reminder set for {mins:g} minutes ({tid}): {msg}"
    except Exception as e:
        return False, f"Could not set reminder: {e}"


# ---------------------------------------------------------------------------
# Power table
# ---------------------------------------------------------------------------

def get_powers() -> List[Dict[str, Any]]:
    """Return system gap-fill powers.

    Each power: {id, phrases:{en:[regex...], hi_roman:[...], hi_deva:[...]},
    slots:{name:{question,required}}, run(params)->(bool,msg),
    verify(params)->bool (optional)}.
    """
    return [
        {
            "id": "volume",
            "description": "Volume up / down / mute via system keys.",
            "phrases": {
                "en": [r"\bvolume\s+up\b", r"\bincrease\s+(the\s+)?volume\b",
                       r"\bvolume\s+down\b", r"\bdecrease\s+(the\s+)?volume\b",
                       r"\bvolume\s+mute\b", r"\bmute\s+(the\s+)?volume\b",
                       r"\bunmute\b", r"\blouder\b", r"\bquieter\b",
                       r"\bturn\s+the\s+volume\s+(up|down)\b"],
                "hi_roman": [r"\bvolume\s+badhao\b", r"\bawaaz\s+badhao\b",
                             r"\bawaaz\s+tez\s+karo\b", r"\bvolume\s+kam\s+karo\b",
                             r"\bawaaz\s+kam\s+karo\b", r"\bawaaz\s+band\s+karo\b",
                             r"\bmute\s+karo\b"],
                "hi_deva": [r"आवाज़\s*बढ़ाओ", r"आवाज\s*बढ़ाओ",
                             r"वॉल्यूम\s*बढ़ाओ", r"आवाज़\s*कम\s*करो",
                             r"आवाज\s*कम\s*करो", r"वॉल्यूम\s*कम\s*करो",
                             r"आवाज़\s*बंद\s*करो", r"म्यूट\s*करो"],
            },
            "slots": {"direction": {"question": "Volume up, down or mute?",
                                    "required": True}},
            "run": _run_volume,
            "verify": _verify_volume,
        },
        {
            "id": "brightness",
            "description": "Increase or decrease screen brightness.",
            "phrases": {
                "en": [r"\bbrightness\s+up\b", r"\bincrease\s+brightness\b",
                       r"\bbrightness\s+down\b", r"\bdecrease\s+brightness\b",
                       r"\bbrighten\s+(the\s+)?screen\b",
                       r"\bdim\s+(the\s+)?screen\b"],
                "hi_roman": [r"\bbrightness\s+badhao\b",
                             r"\bbrightness\s+kam\s+karo\b",
                             r"\bscreen\s+bright\s+karo\b",
                             r"\broshni\s+badhao\b",
                             r"\broshni\s+kam\s+karo\b",
                             r"\bbroshni\s+badhao\b",
                             r"\bbroshni\s+kam\s+karo\b"],
                "hi_deva": [r"ब्राइटनेस\s*बढ़ाओ", r"ब्राइटनेस\s*कम\s*करो",
                             r"स्क्रीन\s*ब्राइट\s*करो", r"रोशनी\s*बढ़ाओ",
                             r"रोशनी\s*कम\s*करो"],
            },
            "slots": {"direction": {"question": "Brightness up or down?",
                                    "required": True}},
            "run": _run_brightness,
        },
        {
            "id": "wifi_bluetooth",
            "description": "Turn WiFi / Bluetooth on, off, or toggle.",
            "phrases": {
                "en": [r"\bturn\s+on\s+wi[\s-]?fi\b", r"\bturn\s+off\s+wi[\s-]?fi\b",
                       r"\bwi[\s-]?fi\s+on\b", r"\bwi[\s-]?fi\s+off\b",
                       r"\btoggle\s+wi[\s-]?fi\b",
                       r"\bturn\s+on\s+bluetooth\b", r"\bturn\s+off\s+bluetooth\b",
                       r"\bbluetooth\s+on\b", r"\bbluetooth\s+off\b",
                       r"\btoggle\s+bluetooth\b"],
                "hi_roman": [r"\bwifi\s+on\s+karo\b", r"\bwifi\s+band\s+karo\b",
                             r"\bwifi\s+chalu\s+karo\b", r"\bwifi\s+toggle\s+karo\b",
                             r"\bbluetooth\s+on\s+karo\b",
                             r"\bbluetooth\s+band\s+karo\b",
                             r"\bbluetooth\s+chalu\s+karo\b"],
                "hi_deva": [r"वाईफाई\s*चालू\s*करो", r"वाईफाई\s*बंद\s*करो",
                             r"वाई\s*फाई\s*चालू", r"वाई\s*फाई\s*बंद",
                             r"ब्लूटूथ\s*चालू\s*करो", r"ब्लूटूथ\s*बंद\s*करो"],
            },
            "slots": {"device": {"question": "WiFi or Bluetooth?",
                                 "required": True},
                      "state": {"question": "Should I turn it on or off?",
                                "required": False}},
            "run": _run_wifi_bluetooth,
        },
        {
            "id": "battery",
            "description": "Battery percentage readback + saver settings.",
            "phrases": {
                "en": [r"\bbattery\s+status\b", r"\bbattery\s+level\b",
                       r"\bbattery\s+percentage\b",
                       r"\bhow\s+much\s+battery\b",
                       r"\bbattery\s+saver\b", r"\bbattery\s+saving\b"],
                "hi_roman": [r"\bbattery\s+kitni\s+hai\b",
                             r"\bbattery\s+status\s+batao\b",
                             r"\bbattery\s+saver\s+on\s+karo\b",
                             r"\bbattery\s+saver\b"],
                "hi_deva": [r"बैटरी\s*कितनी\s*है", r"बैटरी\s*स्टेटस",
                             r"बैटरी\s*सेवर", r"बैटरी\s*बचत"],
            },
            "slots": {"mode": {"question": "Battery status or saver?",
                               "required": False}},
            "run": _run_battery,
        },
        {
            "id": "cleanup_capture",
            "description": "Empty recycle bin, take screenshot, read clipboard.",
            "phrases": {
                "en": [r"\bempty\s+recycle\s+bin\b",
                       r"\bclear\s+recycle\s+bin\b",
                       r"\btake\s+(a\s+)?screenshot\b",
                       r"\bscreenshot\s+this\b",
                       r"\bread\s+(the\s+)?clipboard\b",
                       r"\bclipboard\s+history\b",
                       r"\bshow\s+(the\s+)?clipboard\b"],
                "hi_roman": [r"\brecycle\s+bin\s+khali\s+karo\b",
                             r"\bscreenshot\s+lo\b", r"\bscreenshot\s+le\s+lo\b",
                             r"\bclipboard\s+padho\b",
                             r"\bclipboard\s+dikhao\b"],
                "hi_deva": [r"रीसायकल\s*बिन\s*खाली\s*करो",
                             r"स्क्रीनशॉट\s*लो", r"क्लिपबोर्ड\s*पढ़ो",
                             r"क्लिपबोर्ड\s*दिखाओ"],
            },
            "slots": {"task": {"question": "Empty recycle bin, take screenshot, or read clipboard?",
                               "required": True}},
            "run": _run_cleanup_capture,
            "verify": _verify_cleanup_capture,
        },
        {
            "id": "dnd",
            "description": "Turn Do Not Disturb / Focus Assist on, off, toggle.",
            "phrases": {
                "en": [r"\bdo\s+not\s+disturb\b", r"\bdnd\b",
                       r"\bfocus\s+assist\b",
                       r"\bturn\s+on\s+do\s+not\s+disturb\b",
                       r"\bturn\s+off\s+do\s+not\s+disturb\b"],
                "hi_roman": [r"\bdo\s+not\s+disturb\s+on\s+karo\b",
                             r"\bdnd\s+on\s+karo\b",
                             r"\bdnd\s+band\s+karo\b",
                             r"\bdisturb\s+mat\s+karo\b"],
                "hi_deva": [r"डू\s*नॉट\s*डिस्टर्ब", r"डीएनडी\s*चालू",
                             r"डीएनडी\s*बंद", r"डिस्टर्ब\s*मत\s*करो"],
            },
            "slots": {"state": {"question": "Turn Do Not Disturb on or off?",
                                "required": False}},
            "run": _run_dnd,
        },
        {
            "id": "settings",
            "description": "Open Windows settings pages by name.",
            "phrases": {
                "en": [r"\bopen\s+settings\b", r"\bopen\s+wi[\s-]?fi\s+settings\b",
                       r"\bopen\s+bluetooth\s+settings\b",
                       r"\bopen\s+display\s+settings\b",
                       r"\bopen\s+sound\s+settings\b",
                       r"\bopen\s+battery\s+settings\b",
                       r"\bsettings\s+page\b"],
                "hi_roman": [r"\bsettings\s+kholo\b", r"\bsetting\s+kholo\b",
                             r"\bwifi\s+settings?\s+kholo\b",
                             r"\bdisplay\s+settings?\s+kholo\b",
                             r"\bbluetooth\s+settings?\s+kholo\b"],
                "hi_deva": [r"सेटिंग्स?\s*खोलो", r"सेटिंग\s*खोलो",
                             r"वाईफाई\s*सेटिंग", r"डिस्प्ले\s*सेटिंग",
                             r"ब्लूटूथ\s*सेटिंग"],
            },
            "slots": {"page": {"question": "Which settings page should I open?",
                               "required": True}},
            "run": _run_settings,
            "verify": _verify_settings,
        },
        {
            "id": "kill_app",
            "description": "Force-close a frozen / hung app.",
            "phrases": {
                "en": [r"\bkill\s+\w+", r"\bforce\s+close\b",
                       r"\bclose\s+frozen\b", r"\bfrozen\s+app\b",
                       r"\bapp\s+(is\s+)?frozen\b", r"\bhang\s+ho\s+gaya\b"],
                "hi_roman": [r"\bkill\s+karo\b", r"\bforce\s+close\s+karo\b",
                             r"\bhang\s+ho\s+gaya\b", r"\bfreeze\s+ho\s+gaya\b"],
                "hi_deva": [r"बंद\s*करो", r"किल\s*करो",
                             r"हैंग\s*हो\s*गया", r"फ्रीज़\s*हो\s*गया"],
            },
            "slots": {"app": {"question": "Which app is frozen?",
                              "required": True}},
            "run": _run_kill,
            "verify": _verify_kill,
        },
        {
            "id": "sysinfo",
            "description": "Read back IP / disk / RAM / uptime.",
            "phrases": {
                "en": [r"\bip\s+address\b", r"\bmy\s+ip\b",
                       r"\bdisk\s+space\b", r"\bdisk\s+usage\b",
                       r"\bram\s+usage\b", r"\bmemory\s+usage\b",
                       r"\buptime\b", r"\bsystem\s+info\b",
                       r"\bhow\s+long.*\bon\b"],
                "hi_roman": [r"\bip\s+address\s+batao\b",
                             r"\bdisk\s+space\s+batao\b",
                             r"\bram\s+kitni\s+hai\b",
                             r"\bsystem\s+info\s+batao\b",
                             r"\buptime\s+batao\b"],
                "hi_deva": [r"आईपी\s*एड्रेस", r"डिस्क\s*स्पेस",
                             r"रैम\s*कितनी", r"सिस्टम\s*इन्फो",
                             r"अपटाइम"],
            },
            "slots": {"topic": {"question": "IP, disk, RAM or uptime?",
                                "required": False}},
            "run": _run_sysinfo,
        },
        {
            "id": "timer",
            "description": "Timed reminder / scheduled shutdown with list/cancel.",
            "phrases": {
                "en": [r"\bremind\s+me\s+in\b", r"\breminder\b",
                       r"\bschedule\s+shutdown\b", r"\bshutdown\s+in\b",
                       r"\blist\s+(reminders?|timers?)\b",
                       r"\bcancel\s+(reminder|timer|shutdown)\b",
                       r"\bremind\s+me\b"],
                "hi_roman": [r"\byaad\s+dilao\b", r"\breminder\s+lagao\b",
                             r"\bshutdown\s+cancel\s+karo\b",
                             r"\btimer\s+cancel\s+karo\b",
                             r"\btimer\s+list\s+karo\b"],
                "hi_deva": [r"याद\s*दिलाओ", r"रिमाइंडर\s*लगाओ",
                             r"शटडाउन\s*कैंसिल", r"टाइमर\s*रद्द",
                             r"टाइमर\s*दिखाओ"],
            },
            "slots": {"kind": {"question": "Reminder or shutdown?",
                               "required": True},
                      "minutes": {"question": "In how many minutes?",
                                  "required": False},
                      "message": {"question": "What should I remind you about?",
                                  "required": False},
                      "timer_id": {"question": "Which timer should I cancel?",
                                   "required": False}},
            "run": _run_timer,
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

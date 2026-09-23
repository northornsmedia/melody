"""Melody router — fast intent classification + destructive-action guard via Jev
(TypeSafe System One model) through Vercel AI Gateway. One HTTP request asks
two questions: CHOICE (which intent?) + NOUL (is it destructive?).
Stdlib only. Never raises: returns None on any failure.
Uses the same gateway key as brain.py (config "vercel.key" or AI_GATEWAY_API_KEY).
"""
import json
import os
import urllib.request

import sys

def _find_config():
    candidates = [
        os.path.join(os.path.dirname(sys.executable), "config.json") if getattr(sys, "frozen", False) else None,
        os.path.join(getattr(sys, "_MEIPASS", ""), "config.json") if hasattr(sys, "_MEIPASS") else None,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = _find_config()
ENDPOINT = "https://ai-gateway.vercel.sh/typesafe/v1/systemone"
MODEL = "typesafe-ai/jev"

def _get_registry_intents():
    try:
        import capabilities
        return capabilities.REGISTRY.generate_jev_choices()
    except Exception:
        return {
            "open": "Open or launch an installed application.",
            "type": "Type, write, dictate or compose text.",
            "press": "Press a key or keyboard shortcut.",
            "click": "Click the mouse (left, right, double click).",
            "move": "Move the mouse cursor.",
            "browser": "Browser control: tabs, navigation, search, refresh.",
            "window": "Window control: close/minimize/maximize/switch window.",
            "power": "Power: shutdown, restart, sleep, lock, sign out.",
            "kill": "Force-close / kill an application.",
            "folder": "Open a folder like downloads or documents.",
            "answer": "A question or request for information, not a computer action.",
            "stop": "Stop listening, quit, exit or goodbye.",
            "unknown": "Anything that fits none of the above.",
        }

INTENTS = _get_registry_intents()


def get_conf():
    key = os.environ.get("AI_GATEWAY_API_KEY", "").strip()
    min_conf, dest_thresh = 0.6, 0.7
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        v = (cfg.get("vercel", {}) or {})
        key = key or v.get("key", "").strip()
        j = (cfg.get("jev", {}) or {})
        min_conf = float(j.get("min_confidence", min_conf))
        dest_thresh = float(j.get("destructive_threshold", dest_thresh))
    except Exception:
        pass
    return key, min_conf, dest_thresh


def is_configured():
    key, _, _ = get_conf()
    return bool(key)


def route(text, timeout=15):
    """Classify command. Returns (intent, confidence, destructive) or None."""
    key, _, _ = get_conf()
    if not key or not text.strip():
        return None
    body = json.dumps({
        "model": MODEL,
        "state": text.strip(),
        "questions": {
            "intent": {
                "type": "choice",
                "instructions": "Which computer-control intent matches this voice command?",
                "criteria": INTENTS,
            },
            "destructive": {
                "type": "noul",
                "instructions": "Does this command shut down, restart, force-close an app, or delete data?",
                "criteria": {
                    "true": "Shutdown, restart, kill/force-close, delete, or data loss.",
                    "false": "Harmless: typing, opening, clicking, volume, questions.",
                },
            },
        },
    }).encode()
    try:
        req = urllib.request.Request(
            ENDPOINT, data=body,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
        ans = data.get("answers", {})
        intent_a = ans.get("intent", {})
        dest_a = ans.get("destructive", {})
        intent = str(intent_a.get("choice", "unknown")).lower()
        conf = float(intent_a.get("confidence", 0) or 0)
        dest = float(dest_a.get("noul", 0) or 0)
        if intent not in INTENTS:
            intent = "unknown"
        return intent, conf, dest
    except Exception as e:
        print(f"[router] jev: router error: {e}")
        return None

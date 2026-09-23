"""Generic Searchable-App Skill for Melody.

Generalizes the interaction pattern across all desktop search-and-message apps:
(1) Activate or launch target application
(2) Trigger internal search hotkey (e.g. Ctrl+F, Ctrl+K, Ctrl+L)
(3) Type query (contact name, channel, or song/artist)
(4) Press Enter to navigate/open conversation
(5) Optionally type/paste message and press Enter to send
"""

import os
import subprocess
import time
import webbrowser
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import pyautogui


@dataclass
class SearchableAppConfig:
    app_name: str
    search_hotkey: Tuple[str, ...]
    settle_delay: float = 0.35
    uri: Optional[str] = None
    web_fallback: Optional[str] = None


SEARCHABLE_APPS: Dict[str, SearchableAppConfig] = {
    "whatsapp": SearchableAppConfig(
        app_name="whatsapp",
        search_hotkey=("ctrl", "f"),
        settle_delay=0.35,
        uri="whatsapp:",
        web_fallback="https://web.whatsapp.com",
    ),
    "slack": SearchableAppConfig(
        app_name="slack",
        search_hotkey=("ctrl", "k"),
        settle_delay=0.4,
        uri="slack:",
        web_fallback="https://app.slack.com",
    ),
    "telegram": SearchableAppConfig(
        app_name="telegram",
        search_hotkey=("ctrl", "k"),
        settle_delay=0.35,
        uri="tg:",
        web_fallback="https://web.telegram.org",
    ),
    "discord": SearchableAppConfig(
        app_name="discord",
        search_hotkey=("ctrl", "k"),
        settle_delay=0.4,
        uri="discord:",
        web_fallback="https://discord.com/app",
    ),
    "spotify": SearchableAppConfig(
        app_name="spotify",
        search_hotkey=("ctrl", "l"),
        settle_delay=0.3,
        uri="spotify:",
        web_fallback="https://open.spotify.com",
    ),
}


def register_searchable_app(key: str, config: SearchableAppConfig):
    """Dynamically register a new searchable app (e.g. Teams, Signal, Notion)."""
    SEARCHABLE_APPS[key.lower().strip()] = config


def do_searchable_app(
    app_key: str,
    query: str,
    message: Optional[str] = None,
    session=None,
    speaker=None,
    actions_mod=None,
) -> bool:
    """Execute generic search-and-message interaction on any configured app."""
    key = str(app_key).lower().strip()
    config = SEARCHABLE_APPS.get(key)
    if not config:
        # Fallback to treating key as generic app name with Ctrl+F
        config = SearchableAppConfig(
            app_name=key,
            search_hotkey=("ctrl", "f"),
            settle_delay=0.35,
            uri=f"{key}:",
        )

    clean_query = query.strip().rstrip("?!.,;").strip()
    if not clean_query:
        print(f"[melody] specify what to search for in {config.app_name}.")
        return False

    print(f"[melody] [{config.app_name}] searching: {clean_query!r}")
    if speaker:
        action_verb = "Opening chat with" if message is not None or key in ("whatsapp", "slack", "telegram", "discord") else "Searching"
        speaker.say(f"{action_verb} {clean_query} in {config.app_name.capitalize()}")

    if session:
        session.update(app=config.app_name, contact=clean_query)

    # Resolve activate and open helpers from actions module if available
    activate_fn = getattr(actions_mod, "activate_app_window", None)
    app_map = getattr(actions_mod, "APP_MAP", {})

    activated = False
    if activate_fn:
        activated = activate_fn(config.app_name)

    if not activated:
        target = app_map.get(config.app_name, config.uri or f"{config.app_name}:")
        try:
            if target.endswith(":") or target.startswith("shell:"):
                os.startfile(target)
            else:
                subprocess.Popen(f'start "" "{target}"', shell=True)
        except Exception:
            try:
                if config.uri:
                    subprocess.Popen(f'start {config.uri}', shell=True)
            except Exception:
                if config.web_fallback:
                    webbrowser.open(config.web_fallback)
        # Replace fixed 1.2s sleep with reactive window wait
        do_wait_window = getattr(actions_mod, "do_wait_window", None)
        if do_wait_window:
            do_wait_window(config.app_name, timeout=1.5)
        elif activate_fn:
            activate_fn(config.app_name)
        else:
            time.sleep(0.1)

    # Verify app is in foreground before sending search hotkeys
    if activate_fn and not activate_fn(config.app_name):
        print(f"[melody] [{config.app_name}] focus check failed: window not in foreground.")
        if speaker:
            speaker.say(f"Could not focus {config.app_name.capitalize()}.")
        return False

    # 1. Trigger search hotkey (Ctrl+F, Ctrl+K, Ctrl+L, etc.)
    pyautogui.hotkey(*config.search_hotkey)
    time.sleep(0.05)

    # 2. Type target query
    pyautogui.typewrite(clean_query, interval=0.03)
    time.sleep(0.05)
    pyautogui.press("enter")

    # 3. Optional message composition and sending
    if message:
        time.sleep(0.05)
        # Verify app is still focused before typing message
        if activate_fn and not activate_fn(config.app_name):
            print(f"[melody] [{config.app_name}] focus lost before sending message.")
            if speaker:
                speaker.say(f"Lost focus on {config.app_name.capitalize()}; message not sent.")
            return False

        do_type_fn = getattr(actions_mod, "do_type", None)
        if do_type_fn:
            do_type_fn(message)
        else:
            pyautogui.typewrite(message, interval=0.02)
        time.sleep(0.05)
        pyautogui.press("enter")

    return True


def pick_from_list(items: list, choice: str) -> Optional[dict]:
    """Generic selection from a visual list (Chrome profiles, wifi networks, devices)."""
    if not items:
        return None
    choice_clean = str(choice).strip().lower()
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).lower()
        aliases = [str(a).lower() for a in item.get("aliases", [])]
        if choice_clean == name or choice_clean in aliases or any(a in choice_clean for a in aliases):
            return item
    return items[0]

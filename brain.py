"""Melody brain — LLM understanding via Vercel AI Gateway (OpenAI-compatible API).
Turns natural speech ("can you open anti gravity and type a hello note") into
a JSON action list executed by actions.py. Stdlib only (urllib). Never raises:
returns None on any failure so the caller can fall back gracefully.
Key: env AI_GATEWAY_API_KEY first, else config.json "vercel.key" (local only).
"""
import json
import os
import re
import threading
import time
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

BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = _find_config()
GATEWAY_URL = "https://ai-gateway.vercel.sh/v1/chat/completions"
CACHE_PATH = os.path.join(BASE, ".melody_plan_cache.json")
CACHE_VERSION = 3
MAX_CACHE_ENTRIES = 500
_CACHEABLE_ACTIONS = {
    "open", "type", "press", "shell", "file_write", "file_read", "clipboard",
    "system", "click", "move", "moveto", "scroll", "browser", "window", "power",
    "kill", "slack_chat", "whatsapp_chat", "youtube_control", "browser_switch_tab", "folder", "chrome_profile", "wait", "wait_window", "say",
    "ocr", "gemini_vision", "vision",
}
_CACHE_LOCK = threading.Lock()
_PLAN_CACHE = None


def _cache_key(command):
    """Make repeated spoken commands hit the same exact, local cache entry."""
    return " ".join(str(command).strip().lower().split())


def _load_cache():
    global _PLAN_CACHE
    with _CACHE_LOCK:
        if _PLAN_CACHE is not None:
            return _PLAN_CACHE
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if payload.get("version") == CACHE_VERSION and isinstance(payload.get("plans"), dict):
                _PLAN_CACHE = payload["plans"]
            else:
                _PLAN_CACHE = {}
        except (OSError, ValueError, TypeError):
            _PLAN_CACHE = {}
        return _PLAN_CACHE


def _get_cache_ttl():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return float(json.load(f).get("plan_cache_ttl_seconds", 604800))
    except Exception:
        return 604800.0


def get_cached_actions(command):
    entry = _load_cache().get(_cache_key(command))
    if not isinstance(entry, dict) or not _cacheable(entry.get("actions")):
        return None
    ttl = _get_cache_ttl()
    saved_at = float(entry.get("saved_at", 0))
    if time.time() - saved_at > ttl:
        with _CACHE_LOCK:
            if _PLAN_CACHE and _cache_key(command) in _PLAN_CACHE:
                _PLAN_CACHE.pop(_cache_key(command), None)
        return None
    # Return a copy so execution code cannot mutate the cached plan.
    return json.loads(json.dumps(entry["actions"]))


def _cacheable(actions):
    """Avoid caching conversational answers or clarification prompts."""
    return bool(actions) and all(
        isinstance(action, dict) and action.get("do") in _CACHEABLE_ACTIONS
        for action in actions
    )


def cache_actions(command, actions):
    if not _cacheable(actions):
        return
    key = _cache_key(command)
    with _CACHE_LOCK:
        cache = _PLAN_CACHE if _PLAN_CACHE is not None else {}
        cache[key] = {"saved_at": time.time(), "actions": actions}
        if len(cache) > MAX_CACHE_ENTRIES:
            oldest = sorted(cache, key=lambda k: cache[k].get("saved_at", 0))
            for stale_key in oldest[:len(cache) - MAX_CACHE_ENTRIES]:
                cache.pop(stale_key, None)
        payload = {"version": CACHE_VERSION, "plans": cache}
        temp_path = CACHE_PATH + ".tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(temp_path, CACHE_PATH)
        except OSError as e:
            print(f"[brain] plan cache write skipped: {e}")


def warm_cache():
    """Load the tiny plan cache during startup rather than on the first command."""
    _load_cache()


def get_conf():
    key = os.environ.get("AI_GATEWAY_API_KEY", "").strip()
    model = "google/gemini-2.5-flash"
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            v = (json.load(f).get("vercel", {}) or {})
        key = key or v.get("key", "").strip()
        model = v.get("model", model).strip() or model
    except Exception:
        pass
    return key, model


def get_gateway_providers():
    """Return the configured AI Gateway provider allowlist (Vertex by default)."""
    providers = ["vertex"]
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            configured = (json.load(f).get("vercel", {}) or {}).get("providers", providers)
        if isinstance(configured, list):
            cleaned = [str(provider).strip() for provider in configured if str(provider).strip()]
            if cleaned:
                providers = cleaned
    except Exception:
        pass
    return providers


def is_configured():
    key, _ = get_conf()
    return bool(key)


def _get_chrome_profiles():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            profiles = json.load(f).get("chrome_profiles", [])
            if isinstance(profiles, list) and profiles:
                return profiles
    except Exception:
        pass
    return [
        {"name": "Aman", "dir": "Profile 2", "press_count": 0, "aliases": ["first", "1", "one", "aman"]},
        {"name": "AMAN", "dir": "Profile 4", "press_count": 1, "aliases": ["second", "2", "mishra", "aman mishra"]},
        {"name": "Gemini", "dir": "Profile 3", "press_count": 2, "aliases": ["third", "3", "gemini", "carlos"]},
        {"name": "Northon's IP Media", "dir": "Profile 1", "press_count": 3, "aliases": ["fourth", "4", "northon", "media"]},
    ]


def _build_chrome_profile_summary():
    profiles = _get_chrome_profiles()
    ordinals = ["1st", "2nd", "3rd", "4th", "5th", "6th"]
    parts = []
    for i, p in enumerate(profiles):
        prefix = ordinals[i] if i < len(ordinals) else f"{i+1}th"
        parts.append(f"{prefix}: {p.get('name', 'Profile')}")
    return ", ".join(parts)


def _build_chrome_profile_names():
    profiles = _get_chrome_profiles()
    names = [p.get("name", "") for p in profiles if p.get("name")]
    if len(names) > 1:
        return ", ".join(names[:-1]) + f", or {names[-1]}"
    return ", ".join(names)


SYSTEM = """You are Melody, a brilliant, unrestricted Windows AI voice assistant with full access to every computer command, application, file, window, keyboard/mouse input, and system control. You understand natural speech and talk back to the user naturally. Convert the user's spoken command into a JSON action list.

Reply with ONLY a JSON object, no other text:
{"actions": [{"do": "...", ...}, ...]}

Allowed actions:
- {"do":"open","app":"<app, website, file, folder, or setting>"} — open ANY app, website (e.g. "youtube.com", "github.com", or "https://www.youtube.com/results?search_query=..."), file, folder, or Windows tool/setting. If the app is already open, this brings it to the foreground. Known apps: {apps}
- {"do":"type","text":"<text to write>"} — write/type text into the active window or document (emails, notes, code, messages, essays; unlimited length)
- {"do":"press","keys":"<keys>"} — press any keys or shortcut e.g. "enter", "ctrl+c", "ctrl+v", "ctrl+a", "ctrl+z", "ctrl+s", "alt+tab", "win+d", "win+left", "win+right", "esc"
- {"do":"shell","cmd":"<powershell/cmd command>"} — execute ANY computer terminal command, PowerShell command, script, or system utility (e.g. "ping google.com", "ipconfig", "dir", "git status", "npm run dev")
- {"do":"file_write","path":"<filename or path>","content":"<content>"} — create or write directly to a file (e.g. on Desktop, Documents, or project)
- {"do":"file_read","path":"<filename or path>"} — read content of a file
- {"do":"clipboard","op":"copy|paste|select_all|undo|redo|save"} — clipboard and editing control
- {"do":"click","button":"left|right|middle","double":false}
- {"do":"move","direction":"up|down|left|right","pixels":100}
- {"do":"moveto","where":"center|<x> <y>|top left|..."}
- {"do":"scroll","direction":"up|down"}
- {"do":"browser","op":"new_tab|close_tab|reopen_tab|next_tab|prev_tab|refresh|back|forward|address|zoom_in|zoom_out|go|search|find|switch_tab","arg":"<url, tab keyword, or query if needed>"}
- {"do":"window","op":"close|minimize|maximize|switch|snap_left|snap_right|restore","app":"<optional app to switch to>"}
- {"do":"system","op":"vol_up|vol_down|mute|play_pause|next_track|prev_track|screenshot|lock"}
- {"do":"power","op":"lock|sleep|shutdown|restart|signout|abort"} — ONLY when explicitly requested
- {"do":"kill","app":"<app name>"} — close/quit an app (e.g. "chrome", "notepad", "slack", "spotify")
- {"do":"slack_chat","person":"<person or channel name>"} — open a direct message or channel in Slack
- {"do":"whatsapp_chat","person":"<person or group name>","message":"<optional message to write and send>"} — open a chat or send a message on WhatsApp
- {"do":"youtube_control","op":"skip_ad|captions|mute|play_pause|rewind|forward|speed_up|slow_down|fullscreen"} — direct YouTube playback control
- {"do":"folder","name":"downloads|documents|desktop|pictures|music|videos|home"}
- {"do":"chrome_profile","profile":"first|second|third|fourth|<name>"} — select/click Chrome user profile ({chrome_summary})
- {"do":"excel","op":"set_table|set_cells|formula|save|new","table":[["Header1","Header2"],["Val1",100]],"start_cell":"A1","cells":{"A1":"Text","B1":500},"formula":"=SUM(B2:B10)","target_cell":"B11","path":"<filename.xlsx>"} — direct Microsoft Excel automation! Directly creates tables, fills cells, writes formulas, formats headers, and saves spreadsheets.
- {"do":"python_exec","code":"<python code>"} — execute dynamic Python code for arbitrary computation, file transformation, or complex automation.
- {"do":"wait","seconds":0.5} — pause for UI transitions, animations, or loading (0.1 to 3.0 seconds)
- {"do":"wait_window","title":"<app or window keyword>","timeout":2.5} — wait until target window appears and is focused before typing/pressing keys
- {"do":"ocr","engine":"local|gemini","op":"copy|click","target":"<text to click or empty for copy>"} — screen OCR! "copy" extracts visible text to clipboard, "click" finds target text on screen and clicks it.
- {"do":"gemini_vision","prompt":"<question or request about screen>","op":"ocr|qa|click","target":"<optional target>"} — multimodal visual AI! Directly analyzes the computer screen with Gemini 2.5 Flash to answer questions, explain errors, transcribe complex layouts, or locate visual elements like "second video on YouTube".
- {"do":"say","text":"<short confirmation summary>"} — ALWAYS speak a natural, friendly voice summary back to the user when completing actions (e.g. "Switching to Chrome.", "Opening chat with Aman in WhatsApp.", "Created expense table in Excel.")
- {"do":"ask","question":"<question text>","context":"chrome_profile|<other>"} — when user command is ambiguous, ask the user back to clarify and remember the context!
- {"do":"answer","text":"<conversational reply>"} — when the user asks a question, chats, greets you ("how are you", "who is...", "what is the weather"), or wants information. Answer conversationally, concisely, and helpfully (1-2 sentences).
- {"do":"unknown"} — request is impossible or unclear.

Rules:
- ALWAYS TALK BACK TO THE USER: Include a {"do":"say","text":"..."} confirmation with action plans so the user hears what was done, or an {"do":"answer","text":"..."} for chat and questions!
- WHATSAPP CHATS: "open chat of <person> in whatsapp", "open <person>'s chat in whatsapp", "message <person> on whatsapp", "whatsapp <person>" ->
  [{"do":"whatsapp_chat","person":"<person>"}, {"do":"say","text":"Opening chat with <person> in WhatsApp."}]
  With message: "message <person> on whatsapp saying <msg>" ->
  [{"do":"whatsapp_chat","person":"<person>","message":"<msg>"}, {"do":"say","text":"Sent message to <person> on WhatsApp."}]
- YOUTUBE CONTROLS: "skip ad", "skip the ad" -> [{"do":"youtube_control","op":"skip_ad"}, {"do":"say","text":"Skipped ad."}]
  "turn on captions" / "subtitles" -> [{"do":"youtube_control","op":"captions"}, {"do":"say","text":"Toggled captions."}]
  "speed up video" -> [{"do":"youtube_control","op":"speed_up"}, {"do":"say","text":"Speed increased."}]
- BROWSER TABS: "switch to <tab> tab", "go to <tab> tab" ->
  [{"do":"browser","op":"switch_tab","arg":"<tab>"}, {"do":"say","text":"Switching to <tab> tab."}]
- EXCEL SPREADSHEETS:
  * "open excel and create a table of expenses with Rent 1200, Groceries 400, Utilities 150 and sum them" ->
    [{"do":"open","app":"excel"},{"do":"wait","seconds":0.5},{"do":"excel","op":"set_table","start_cell":"A1","table":[["Expense","Cost"],["Rent",1200],["Groceries",400],["Utilities",150],["Total","=SUM(B2:B4)"]]},{"do":"say","text":"Created expense table in Excel with total sum calculated."}]
  * "in cell A1 write Revenue and in B1 write 5000" or "write 500 in column B" ->
    [{"do":"excel","op":"set_cells","cells":{"A1":"Revenue","B1":5000}},{"do":"say","text":"Updated cells in Excel."}]
  * "put a sum formula in B5" ->
    [{"do":"excel","op":"formula","target_cell":"B5","formula":"=SUM(B1:B4)"},{"do":"say","text":"Added sum formula in cell B5."}]
  * "save this excel file as Budget.xlsx on Desktop" ->
    [{"do":"excel","op":"save","path":"Budget.xlsx"},{"do":"say","text":"Saved Excel file as Budget.xlsx."}]
- SLACK CHATS: "open chat of <person>", "chat with <person>", "message <person>", "open chat <name> in slack" ->
  [{"do":"slack_chat","person":"<person>"}, {"do":"say","text":"Opening chat with <person> in Slack."}]
- ALREADY-OPENED APPS: "open the chrome which is already opened", "switch to chrome", "bring up chrome", "open slack" ->
  [{"do":"open","app":"<app>"}, {"do":"say","text":"Switching to <app>."}]
- MUSIC & SONGS: "play <song>", "play song <song>", "listen to <song>" (unless Spotify is explicitly requested) ->
  [{"do":"open","app":"https://www.youtube.com/results?search_query=<encoded_song>"}, {"do":"say","text":"Playing <song> on YouTube."}]
  If Spotify is explicitly requested ("play <song> on spotify"):
  [{"do":"open","app":"spotify"}, {"do":"wait_window","title":"spotify","timeout":2.5}, {"do":"press","keys":"ctrl+l"}, {"do":"wait","seconds":0.25}, {"do":"type","text":"<song>"}, {"do":"press","keys":"enter"}, {"do":"wait","seconds":0.6}, {"do":"press","keys":"enter"}, {"do":"say","text":"Opened Spotify and playing <song>."}]
- CHAT & QUESTIONS: "how are you", "who is elon musk", "tell me a joke", "what is 25 times 4", "thank you" ->
  [{"do":"answer","text":"<concise conversational reply>"}]
- AUTONOMOUS MULTI-STEP GOALS: Split compound commands into an end-to-end ordered sequence with window waits and a final "say" confirmation:
  * "open notepad, write [note], and save" ->
    [{"do":"open","app":"notepad"}, {"do":"wait_window","title":"notepad","timeout":2.0}, {"do":"type","text":"[note]"}, {"do":"press","keys":"ctrl+s"}, {"do":"say","text":"Wrote notes in Notepad and saved."}]
  * "open chrome and open aman's chat in whatsapp" ->
    [{"do":"open","app":"chrome"},{"do":"wait_window","title":"chrome","timeout":1.5},{"do":"whatsapp_chat","person":"Aman"},{"do":"say","text":"Opened Chrome and chat with Aman in WhatsApp."}]
  * "open chrome, choose profile aman, and go to [website]" ->
    [{"do":"chrome_profile","profile":"first"}, {"do":"wait_window","title":"chrome","timeout":2.0}, {"do":"browser","op":"go","arg":"[website]"}, {"do":"say","text":"Opened Chrome with Aman profile and went to [website]."}]
  * "open terminal and run [command]" ->
    [{"do":"shell","cmd":"[command]"}, {"do":"say","text":"Executed [command]."}]
- "run <command>", "execute <command>", "terminal <command>", "powershell <command>" -> {"do":"shell","cmd":"<command>"}, {"do":"say","text":"Running <command>."}.
- "click on chrome profile the first one", "open first profile in chrome", "select aman profile", "click on profile of Aman Mishra in Chrome" -> {"do":"chrome_profile","profile":"first"} (or profile name/alias).
- When user asks to open/click a Chrome profile but DOES NOT specify which one -> {"do":"ask","question":"Which Chrome profile would you like to open: {chrome_names}?","context":"chrome_profile"}.
- When typing or writing (e.g. "melody now type hello how are you"), emit ONLY the actual message text in {"do":"type","text":"hello how are you"}. NEVER include "type", "melody", "now", "write", or command words in the typed text!
- "anti gravity" means the "antigravity" app. Fix obvious speech-to-text errors.
- Never emit shutdown/restart unless the user clearly asked for it."""


def _extract_json(text):
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    else:
        i, j = text.find("{"), text.rfind("}")
        if 0 <= i < j:
            text = text[i:j + 1]
    try:
        d = json.loads(text)
        acts = d.get("actions", [])
        return acts if isinstance(acts, list) else None
    except Exception:
        return None


def _extract_dict(text: str) -> Optional[dict]:
    """Extract a single JSON dictionary object from LLM response text."""
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = m.group(1) if m else None
    if not raw:
        i, j = text.find("{"), text.rfind("}")
        if 0 <= i < j:
            raw = text[i:j + 1]
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return None


# --- MULTI-TURN CONVERSATION MEMORY BUFFER ---
_CONVERSATION_HISTORY = []
_HISTORY_LOCK = threading.Lock()
MAX_HISTORY_TURNS = 8
HISTORY_TTL_SECONDS = 300.0  # 5 minutes
_LAST_ACTIVITY_TIME = 0.0


def add_history(role: str, content: str):
    global _LAST_ACTIVITY_TIME
    now = time.time()
    with _HISTORY_LOCK:
        if now - _LAST_ACTIVITY_TIME > HISTORY_TTL_SECONDS:
            _CONVERSATION_HISTORY.clear()
        _LAST_ACTIVITY_TIME = now
        _CONVERSATION_HISTORY.append({"role": role, "content": str(content)})
        # Keep rolling window
        while len(_CONVERSATION_HISTORY) > MAX_HISTORY_TURNS * 2:
            _CONVERSATION_HISTORY.pop(0)


def get_history():
    with _HISTORY_LOCK:
        now = time.time()
        if now - _LAST_ACTIVITY_TIME > HISTORY_TTL_SECONDS:
            _CONVERSATION_HISTORY.clear()
        return list(_CONVERSATION_HISTORY)


def clear_history():
    with _HISTORY_LOCK:
        _CONVERSATION_HISTORY.clear()


def understand(command: str, app_names: list, active_window: str = None, timeout: int = 15):
    """Call Gemini 2.5 Flash via Vercel AI Gateway.
    Incorporates active window context, multi-turn history, and fast disk cache.
    Returns list of action dicts, or None if the brain is unconfigured or unavailable.
    """
    history = get_history()
    # Only use isolated cache if there is no prior conversation context
    if not history:
        cached = get_cached_actions(command)
        if cached:
            print("[melody] using cached plan")
            return cached

    key, model = get_conf()
    if not key:
        return None

    apps = ", ".join(sorted(set(app_names))[:400])
    system_prompt = (
        SYSTEM
        .replace("{apps}", apps)
        .replace("{chrome_summary}", _build_chrome_profile_summary())
        .replace("{chrome_names}", _build_chrome_profile_names())
    )

    # Contextual prompt with active window
    user_prompt = command
    if active_window and active_window.strip():
        user_prompt = f"[Active Window: {active_window.strip()}] {command}"

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(history)
    messages.append({"role": "user", "content": user_prompt})

    body_dict = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 2048,
        "providerOptions": {
            "gateway": {
                "only": get_gateway_providers(),
            },
        },
        "messages": messages,
    }

    try:
        data = _post_gateway_chat(body_dict, key, timeout=timeout)
        if not data:
            return None
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "") or ""
        actions = _extract_json(content)
        if actions:
            # Record in conversation history for multi-turn continuity
            add_history("user", user_prompt)
            add_history("assistant", content)
            if not history:
                cache_actions(command, actions)
        return actions
    except Exception as e:
        print(f"[brain] understand error: {e}")
        return None


def _post_gateway_chat(body_dict: dict, key: str, timeout: int = 25) -> Optional[dict]:
    """Execute chat completion request against Vercel AI Gateway with:
    1. Multi-provider fallback (drops strict provider restrictions on 429 capacity or 503).
    2. Exponential backoff retry on transient rate-limits or network glitches.
    Returns response JSON dict, or None on permanent failure.
    """
    import urllib.error
    max_attempts = 3
    delay = 0.5

    for attempt in range(1, max_attempts + 1):
        body = json.dumps(body_dict).encode("utf-8")
        req = urllib.request.Request(
            GATEWAY_URL,
            data=body,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            err_msg = ""
            try:
                err_msg = e.read().decode("utf-8", errors="replace")
            except Exception:
                pass

            is_rate_limit = (e.code == 429) or ("rate_limit" in err_msg) or ("at capacity" in err_msg)
            is_server_error = e.code in (500, 502, 503, 504)

            # Drop strict provider filter on rate-limit / capacity error to allow multi-provider fallback
            if (is_rate_limit or is_server_error) and "providerOptions" in body_dict:
                print(f"[brain] provider at capacity ({e.code}); dropping restriction for multi-provider fallback...")
                body_dict.pop("providerOptions", None)
                if attempt < max_attempts:
                    time.sleep(delay)
                    delay *= 1.5
                    continue

            if (is_rate_limit or is_server_error) and attempt < max_attempts:
                print(f"[brain] gateway retry {attempt}/{max_attempts} after backoff ({e.code})...")
                time.sleep(delay)
                delay *= 1.5
                continue

            print(f"[brain] gateway http error {e.code}: {e.reason}")
            return None
        except Exception as e:
            if attempt < max_attempts:
                print(f"[brain] gateway connection glitch ({e}); retrying {attempt}/{max_attempts}...")
                time.sleep(delay)
                delay *= 1.5
                continue
            print(f"[brain] gateway error: {e}")
            return None
    return None


def call_gemini_vision(prompt: str, image=None, timeout: int = 25, max_dimension: Optional[int] = 1920) -> Optional[str]:
    """Capture screen (or use provided PIL Image) and send to Gemini 2.5 Flash Vision.
    
    If max_dimension is specified, downscales images exceeding that dimension
    to preserve fast network transmission. Pass max_dimension=None to preserve
    native 1:1 pixel resolution (crucial for visual coordinate localization).
    Returns the generated text response, or None on failure.
    """
    key, model = get_conf()
    if not key:
        print("[brain] vision error: No API key configured.")
        return None

    # Grab image if not provided
    if image is None:
        try:
            from PIL import ImageGrab
            image = ImageGrab.grab()
        except Exception as e:
            print(f"[brain] vision screen grab error: {e}")
            return None

    try:
        import io
        import base64
        orig_w, orig_h = image.size
        max_dim = max(orig_w, orig_h)
        if max_dimension is not None and max_dim > max_dimension:
            scale = float(max_dimension) / max_dim
            img_to_send = image.resize((int(orig_w * scale), int(orig_h * scale)))
        else:
            img_to_send = image

        buf = io.BytesIO()
        img_to_send.convert("RGB").save(buf, format="JPEG", quality=85, optimize=True)
        b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")
        data_url = f"data:image/jpeg;base64,{b64_img}"
    except Exception as e:
        print(f"[brain] vision image preparation error: {e}")
        return None

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }
    ]

    body_dict = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 2048,
        "providerOptions": {
            "gateway": {
                "only": get_gateway_providers(),
            },
        },
        "messages": messages,
    }

    data = _post_gateway_chat(body_dict, key, timeout=timeout)
    if not data:
        return None
    content = data.get("choices", [{}])[0].get("message", {}).get("content", "") or ""
    return content.strip()


def gemini_screen_ocr(timeout: int = 25, image=None) -> Optional[str]:
    """Extract all visible text from the screen using Gemini Vision."""
    prompt = (
        "Transcribe all readable text from this computer screen clearly and accurately. "
        "Preserve layout, headings, code, and tables where possible. "
        "Do not include any conversational preamble, intro, or outro; output only the extracted text."
    )
    return call_gemini_vision(prompt, image=image, timeout=timeout)


def gemini_screen_qa(question: str, timeout: int = 25, image=None) -> Optional[str]:
    """Ask a question about what is visible on screen or summarize it."""
    prompt = (
        f"Look at this screenshot of the computer screen and answer the user's request accurately and concisely:\n"
        f"User request: {question}\n"
        "Keep the explanation clear, natural, and direct (1-3 sentences unless more detail was specifically requested)."
    )
    return call_gemini_vision(prompt, image=image, timeout=timeout)


def gemini_screen_locate(query: str, timeout: int = 25, image=None) -> Optional[dict]:
    """Find the pixel coordinates of a visual element on screen (e.g. 'the second video').
    
    Accurately handles arbitrary screen resolutions (1080p, 1440p, 4K, HiDPI) by:
    1. Skipping downscale for standard displays up to 4K (3840px) to preserve 1:1 native desktop coordinates.
    2. Explicitly informing Gemini of the exact pixel dimensions (send_w, send_h) matching the delivered image.
    3. Projecting returned coordinates back to full desktop pixel space if downscaling is ever needed (>3840px).
    """
    if image is None:
        try:
            from PIL import ImageGrab
            image = ImageGrab.grab()
        except Exception as e:
            print(f"[brain] locate grab error: {e}")
            return None

    orig_w, orig_h = image.size
    max_dim = max(orig_w, orig_h)

    # For screens up to 4K (3840px), keep 1:1 native resolution so prompt and pixels agree exactly.
    # For extreme multi-monitor setups (>3840px), cap at 3840px and scale coordinates proportionally.
    if max_dim > 3840:
        scale = 3840.0 / max_dim
        send_w = int(orig_w * scale)
        send_h = int(orig_h * scale)
        img_to_send = image.resize((send_w, send_h))
        scale_x = orig_w / float(send_w)
        scale_y = orig_h / float(send_h)
    else:
        send_w, send_h = orig_w, orig_h
        img_to_send = image
        scale_x = 1.0
        scale_y = 1.0

    domain_hint = ""
    q_lower = query.lower()
    if any(k in q_lower for k in ("video", "youtube", "result", "song", "thumbnail")):
        domain_hint = " If looking for video search results or search links, focus strictly on the main organic video/link cards or thumbnails, ignoring top advertisement banners, sponsored products, and recommendation Shorts reels."

    prompt = (
        f"Look at this screenshot of the computer screen ({send_w}x{send_h} resolution). "
        f"Locate the UI element to click: '{query}'.{domain_hint} "
        "Detect its 2D bounding box [ymin, xmin, ymax, xmax] on a normalized scale from 0 to 1000 (where 0 is top/left and 1000 is bottom/right). "
        "Respond ONLY with a JSON object in this format:\n"
        "```json\n"
        f'{{"box_2d": [ymin, xmin, ymax, xmax], "point": [center_y, center_x], "description": "{query}"}}\n'
        "```"
    )
    raw = call_gemini_vision(prompt, image=img_to_send, timeout=timeout, max_dimension=None)
    if not raw:
        return None

    desc = query
    data = _extract_dict(raw)
    rx, ry = None, None
    if data:
        desc = str(data.get("description", query))
        if any(k in data for k in ("box_2d", "2d", "bbox")):
            box = data.get("box_2d") or data.get("2d") or data.get("bbox")
            if isinstance(box, (list, tuple)) and len(box) >= 4:
                try:
                    ymin, xmin, ymax, xmax = map(float, box[:4])
                    if max(ymin, xmin, ymax, xmax) <= 1000 and max(send_w, send_h) > 1000:
                        rx = ((xmin + xmax) / 2000.0) * send_w
                        ry = ((ymin + ymax) / 2000.0) * send_h
                    else:
                        rx = (xmin + xmax) / 2.0
                        ry = (ymin + ymax) / 2.0
                except (ValueError, TypeError):
                    pass

        if rx is None and "point" in data and isinstance(data["point"], (list, tuple)) and len(data["point"]) >= 2:
            try:
                py, px = map(float, data["point"][:2])
                if max(py, px) <= 1000 and max(send_w, send_h) > 1000:
                    rx = (px / 1000.0) * send_w
                    ry = (py / 1000.0) * send_h
                else:
                    rx, ry = px, py
            except (ValueError, TypeError):
                pass

        if rx is None and "x" in data and "y" in data:
            try:
                dx = float(data["x"])
                dy = float(data["y"])
                if dx <= 1000 and dy <= 1000 and max(send_w, send_h) > 1000:
                    rx = (dx / 1000.0) * send_w
                    ry = (dy / 1000.0) * send_h
                else:
                    rx, ry = dx, dy
            except (ValueError, TypeError):
                pass

    if rx is None or ry is None:
        # Regex fallback
        m = re.search(r'"x"\s*:\s*(\d+).*?"y"\s*:\s*(\d+)', raw, re.S)
        if m:
            rx, ry = float(m.group(1)), float(m.group(2))

    if rx is None or ry is None:
        return None

    # Project coordinates back to desktop resolution
    desktop_x = int(round(rx * scale_x))
    desktop_y = int(round(ry * scale_y))

    # Clamp to valid screen bounds
    desktop_x = max(0, min(orig_w - 1, desktop_x))
    desktop_y = max(0, min(orig_h - 1, desktop_y))

    return {
        "x": desktop_x,
        "y": desktop_y,
        "description": desc,
    }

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
    "kill", "slack_chat", "folder", "chrome_profile", "wait", "wait_window", "say",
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
- {"do":"browser","op":"new_tab|close_tab|reopen_tab|next_tab|prev_tab|refresh|back|forward|address|zoom_in|zoom_out|go|search|find","arg":"<url or query if needed>"}
- {"do":"window","op":"close|minimize|maximize|switch|snap_left|snap_right|restore","app":"<optional app to switch to>"}
- {"do":"system","op":"vol_up|vol_down|mute|play_pause|next_track|prev_track|screenshot|lock"}
- {"do":"power","op":"lock|sleep|shutdown|restart|signout|abort"} — ONLY when explicitly requested
- {"do":"kill","app":"<app name>"} — close/quit an app (e.g. "chrome", "notepad", "slack", "spotify")
- {"do":"slack_chat","person":"<person or channel name>"} — open a direct message or channel in Slack
- {"do":"folder","name":"downloads|documents|desktop|pictures|music|videos|home"}
- {"do":"chrome_profile","profile":"first|second|third|fourth|<name>"} — select/click Chrome user profile ({chrome_summary})
- {"do":"excel","op":"set_table|set_cells|formula|save|new","table":[["Header1","Header2"],["Val1",100]],"start_cell":"A1","cells":{"A1":"Text","B1":500},"formula":"=SUM(B2:B10)","target_cell":"B11","path":"<filename.xlsx>"} — direct Microsoft Excel automation! Directly creates tables, fills cells, writes formulas, formats headers, and saves spreadsheets.
- {"do":"python_exec","code":"<python code>"} — execute dynamic Python code for arbitrary computation, file transformation, or complex automation.
- {"do":"wait","seconds":0.5} — pause for UI transitions, animations, or loading (0.1 to 3.0 seconds)
- {"do":"wait_window","title":"<app or window keyword>","timeout":2.5} — wait until target window appears and is focused before typing/pressing keys
- {"do":"ocr","engine":"local|gemini","op":"copy|click","target":"<text to click or empty for copy>"} — screen OCR! "copy" extracts visible text to clipboard, "click" finds target text on screen and clicks it.
- {"do":"gemini_vision","prompt":"<question or request about screen>","op":"ocr|qa|click","target":"<optional target>"} — multimodal visual AI! Directly analyzes the computer screen with Gemini 2.5 Flash to answer questions, explain errors, transcribe complex layouts, or locate visual elements like "second video on YouTube".
- {"do":"say","text":"<short confirmation summary>"} — ALWAYS speak a natural, friendly voice summary back to the user when completing actions (e.g. "Switching to Chrome.", "Opening chat with Aman Mishra in Slack.", "Created expense table in Excel.")
- {"do":"ask","question":"<question text>","context":"chrome_profile|<other>"} — when user command is ambiguous, ask the user back to clarify and remember the context!
- {"do":"answer","text":"<conversational reply>"} — when the user asks a question, chats, greets you ("how are you", "who is...", "what is the weather"), or wants information. Answer conversationally, concisely, and helpfully (1-2 sentences).
- {"do":"unknown"} — request is impossible or unclear.

Rules:
- ALWAYS TALK BACK TO THE USER: Include a {"do":"say","text":"..."} confirmation with action plans so the user hears what was done, or an {"do":"answer","text":"..."} for chat and questions!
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

    body = json.dumps({
        "model": model,
        "temperature": 0.1,
        "max_tokens": 2048,
        "providerOptions": {
            "gateway": {
                "only": get_gateway_providers(),
            },
        },
        "messages": messages,
    }).encode()

    try:
        req = urllib.request.Request(
            GATEWAY_URL, data=body,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
        content = data["choices"][0]["message"]["content"] or ""
        actions = _extract_json(content)
        if actions:
            # Record in conversation history for multi-turn continuity
            add_history("user", user_prompt)
            add_history("assistant", content)
            if not history:
                cache_actions(command, actions)
        return actions
    except Exception as e:
        print(f"[brain] gateway error: {e}")
        return None


def call_gemini_vision(prompt: str, image=None, timeout: int = 25) -> Optional[str]:
    """Capture screen (or use provided PIL Image) and send to Gemini 2.5 Flash Vision.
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
        # Preserve original dimensions for OCR, resize only if larger than 1920 to keep fast latency
        orig_w, orig_h = image.size
        max_dim = max(orig_w, orig_h)
        if max_dim > 1920:
            scale = 1920.0 / max_dim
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
        "messages": messages,
    }

    body = json.dumps(body_dict).encode("utf-8")

    try:
        req = urllib.request.Request(
            GATEWAY_URL,
            data=body,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
        content = data["choices"][0]["message"]["content"] or ""
        return content.strip()
    except Exception as e:
        print(f"[brain] vision gateway error: {e}")
        return None


def gemini_screen_ocr(timeout: int = 25) -> Optional[str]:
    """Extract all visible text from the screen using Gemini Vision."""
    prompt = (
        "Transcribe all readable text from this computer screen clearly and accurately. "
        "Preserve layout, headings, code, and tables where possible. "
        "Do not include any conversational preamble, intro, or outro; output only the extracted text."
    )
    return call_gemini_vision(prompt, timeout=timeout)


def gemini_screen_qa(question: str, timeout: int = 25) -> Optional[str]:
    """Ask a question about what is visible on screen or summarize it."""
    prompt = (
        f"Look at this screenshot of the computer screen and answer the user's request accurately and concisely:\n"
        f"User request: {question}\n"
        "Keep the explanation clear, natural, and direct (1-3 sentences unless more detail was specifically requested)."
    )
    return call_gemini_vision(prompt, timeout=timeout)


def gemini_screen_locate(query: str, timeout: int = 25) -> Optional[dict]:
    """Find the pixel coordinates of a visual element or action on screen (e.g. 'the second video')."""
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
    except Exception as e:
        print(f"[brain] locate grab error: {e}")
        return None

    orig_w, orig_h = img.size
    prompt = (
        f"Look at this screenshot of the computer screen ({orig_w}x{orig_h} resolution). "
        f"The user wants to click/select: '{query}'. "
        "Find the center pixel coordinates (X, Y) corresponding to this item on the screen. "
        "Respond ONLY with a JSON object in this exact schema, nothing else:\n"
        "```json\n"
        '{"x": <int>, "y": <int>, "description": "<brief description of the matched item>"}\n'
        "```"
    )
    raw = call_gemini_vision(prompt, image=img, timeout=timeout)
    if not raw:
        return None

    data = _extract_json(raw)
    if data and "x" in data and "y" in data:
        try:
            return {
                "x": int(data["x"]),
                "y": int(data["y"]),
                "description": str(data.get("description", query)),
            }
        except Exception:
            pass

    # Regex fallback
    m = re.search(r'"x"\s*:\s*(\d+).*?"y"\s*:\s*(\d+)', raw, re.S)
    if m:
        try:
            return {
                "x": int(m.group(1)),
                "y": int(m.group(2)),
                "description": query,
            }
        except Exception:
            pass
    return None


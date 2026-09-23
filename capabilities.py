"""Melody Capability Registry.

Single source of truth defining every capability Melody possesses:
(1) What it does (LLM & human documentation)
(2) What parameters it accepts and validates
(3) How to run it (handler function)
(4) How to verify it succeeded (closed-loop verification)

Generates the Gemini system prompt tool definitions, Jev choices,
and action validation logic from this unified table.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class Capability:
    name: str
    description: str
    schema: Dict[str, Any]
    handler_name: str
    category: str = "core"
    verifier_name: Optional[str] = None
    examples: List[str] = field(default_factory=list)


class CapabilityRegistry:
    def __init__(self):
        self._capabilities: Dict[str, Capability] = {}

    def register(self, cap: Capability):
        self._capabilities[cap.name.lower().strip()] = cap

    def get(self, name: str) -> Optional[Capability]:
        return self._capabilities.get(str(name).lower().strip())

    def all(self) -> List[Capability]:
        return list(self._capabilities.values())

    def validate_action(self, action: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """Validate that an action dictionary conforms to its capability schema."""
        if not isinstance(action, dict):
            return False, "Action must be a JSON object"
        do = str(action.get("do", "")).lower().strip()
        if not do:
            return False, "Missing 'do' action identifier"
        cap = self.get(do)
        if not cap:
            return False, f"Unknown action: '{do}'"
        # Validate required fields
        for field_name, spec in cap.schema.items():
            if spec.get("required", False) and field_name not in action:
                return False, f"Action '{do}' missing required parameter: '{field_name}'"
        return True, None

    def generate_gemini_prompt_text(self, apps_summary: str = "") -> str:
        """Dynamically generate the Allowed Actions tool specification for Gemini."""
        lines = ["Allowed actions:"]
        for cap in self.all():
            lines.append(f"- {cap.description}")
        return "\n".join(lines)

    def generate_jev_choices(self) -> Dict[str, str]:
        """Generate Jev intent choices from registry capabilities."""
        choices = {}
        for cap in self.all():
            desc = cap.description.split("—")[-1].strip() if "—" in cap.description else cap.description
            choices[cap.name] = desc
        choices["stop"] = "Stop listening, quit, exit or goodbye."
        choices["unknown"] = "Anything that fits none of the above."
        return choices

    def generate_help_text(self) -> str:
        """Generate command help text from registry capabilities."""
        lines = ["Available Melody capabilities:"]
        for cap in self.all():
            lines.append(f"  • {cap.name}: {cap.description}")
        return "\n".join(lines)


# Singleton Registry Instance
REGISTRY = CapabilityRegistry()

# Register core capabilities
REGISTRY.register(Capability(
    name="open",
    description='{"do":"open","app":"<app, website, file, folder, or setting>"} — open ANY app, website, file, folder, or setting. Known apps: {apps}',
    schema={"app": {"type": str, "required": True}},
    handler_name="do_open",
    category="core",
    verifier_name="verify_app_active",
))

REGISTRY.register(Capability(
    name="type",
    description='{"do":"type","text":"<text to write>"} — write/type text into active window or document (unlimited length)',
    schema={"text": {"type": str, "required": True}},
    handler_name="do_type",
    category="core",
))

REGISTRY.register(Capability(
    name="press",
    description='{"do":"press","keys":"<keys>"} — press any keys or shortcut e.g. "enter", "ctrl+c", "ctrl+v", "ctrl+a", "alt+tab", "win+d"',
    schema={"keys": {"type": str, "required": True}},
    handler_name="do_press",
    category="core",
))

REGISTRY.register(Capability(
    name="shell",
    description='{"do":"shell","cmd":"<powershell/cmd command>"} — execute ANY computer terminal command, script, or system utility',
    schema={"cmd": {"type": str, "required": True}, "speak": {"type": bool, "required": False}},
    handler_name="do_shell",
    category="system",
))

REGISTRY.register(Capability(
    name="file_write",
    description='{"do":"file_write","path":"<filename or path>","content":"<content>"} — create or write directly to a file',
    schema={"path": {"type": str, "required": True}, "content": {"type": str, "required": True}},
    handler_name="do_file_write",
    category="file",
    verifier_name="verify_file_written",
))

REGISTRY.register(Capability(
    name="file_read",
    description='{"do":"file_read","path":"<filename or path>"} — read content of a file',
    schema={"path": {"type": str, "required": True}},
    handler_name="do_file_read",
    category="file",
))

REGISTRY.register(Capability(
    name="clipboard",
    description='{"do":"clipboard","op":"copy|paste|select_all|undo|redo|save"} — clipboard and editing control',
    schema={"op": {"type": str, "required": True}, "text": {"type": str, "required": False}},
    handler_name="do_clipboard",
    category="core",
    verifier_name="verify_clipboard",
))

REGISTRY.register(Capability(
    name="searchable_app",
    description='{"do":"searchable_app","app":"whatsapp|slack|telegram|discord|spotify","query":"<name/song>","message":"<optional text>"} — unified search, chat navigation, and messaging across desktop apps',
    schema={"app": {"type": str, "required": True}, "query": {"type": str, "required": True}, "message": {"type": str, "required": False}},
    handler_name="do_searchable_app",
    category="messaging",
))

REGISTRY.register(Capability(
    name="whatsapp_chat",
    description='{"do":"whatsapp_chat","person":"<name>","message":"<optional text>"} — open a chat or send a message on WhatsApp',
    schema={"person": {"type": str, "required": True}, "message": {"type": str, "required": False}},
    handler_name="do_whatsapp_chat",
    category="messaging",
))

REGISTRY.register(Capability(
    name="slack_chat",
    description='{"do":"slack_chat","person":"<person or channel>"} — open a direct message or channel in Slack',
    schema={"person": {"type": str, "required": True}},
    handler_name="do_slack_chat",
    category="messaging",
))

REGISTRY.register(Capability(
    name="youtube_control",
    description='{"do":"youtube_control","op":"skip_ad|captions|mute|play_pause|rewind|forward|speed_up|slow_down|fullscreen"} — direct YouTube playback control',
    schema={"op": {"type": str, "required": True}},
    handler_name="do_youtube_control",
    category="media",
))

REGISTRY.register(Capability(
    name="browser",
    description='{"do":"browser","op":"new_tab|close_tab|reopen_tab|next_tab|prev_tab|refresh|back|forward|address|downloads|zoom_in|zoom_out|go|search|find|switch_tab","arg":"<url/query>"} — browser controls',
    schema={"op": {"type": str, "required": True}, "arg": {"type": str, "required": False}},
    handler_name="_run_brain_browser",
    category="browser",
))

REGISTRY.register(Capability(
    name="browser_switch_tab",
    description='{"do":"browser_switch_tab","tab":"<tab name>"} — search and switch to open browser tab via Chrome/Edge Tab Search',
    schema={"tab": {"type": str, "required": True}},
    handler_name="do_browser_switch_tab",
    category="browser",
))

REGISTRY.register(Capability(
    name="window",
    description='{"do":"window","op":"close|minimize|maximize|switch|snap_left|snap_right|restore","app":"<optional app>"} — desktop window management',
    schema={"op": {"type": str, "required": True}, "app": {"type": str, "required": False}},
    handler_name="_run_brain_window",
    category="system",
))

REGISTRY.register(Capability(
    name="system",
    description='{"do":"system","op":"vol_up|vol_down|mute|play_pause|next_track|prev_track|screenshot|lock"} — media and volume hardware control',
    schema={"op": {"type": str, "required": True}},
    handler_name="do_system",
    category="system",
))

REGISTRY.register(Capability(
    name="power",
    description='{"do":"power","op":"lock|sleep|shutdown|restart|signout|abort"} — computer power states (only when explicitly requested)',
    schema={"op": {"type": str, "required": True}},
    handler_name="do_power",
    category="system",
))

REGISTRY.register(Capability(
    name="kill",
    description='{"do":"kill","app":"<app name>"} — close/quit an app process (e.g. "chrome", "notepad", "slack")',
    schema={"app": {"type": str, "required": True}},
    handler_name="do_kill",
    category="system",
))

REGISTRY.register(Capability(
    name="folder",
    description='{"do":"folder","name":"downloads|documents|desktop|pictures|music|videos|home"} — open standard user folders',
    schema={"name": {"type": str, "required": True}},
    handler_name="do_open_folder",
    category="core",
))

REGISTRY.register(Capability(
    name="chrome_profile",
    description='{"do":"chrome_profile","profile":"first|second|third|fourth|<name>"} — select/switch Chrome profile',
    schema={"profile": {"type": str, "required": True}},
    handler_name="do_chrome_profile",
    category="core",
))

REGISTRY.register(Capability(
    name="excel",
    description='{"do":"excel","op":"set_table|set_cells|formula|save|new","table":[[...]],"start_cell":"A1","cells":{...},"formula":"...","path":"..."} — Microsoft Excel automation',
    schema={"op": {"type": str, "required": True}},
    handler_name="do_excel",
    category="office",
))

REGISTRY.register(Capability(
    name="python_exec",
    description='{"do":"python_exec","code":"<python code>"} — execute dynamic Python code for computation or data transformation',
    schema={"code": {"type": str, "required": True}},
    handler_name="do_python_exec",
    category="system",
))

REGISTRY.register(Capability(
    name="draw",
    description='{"do":"draw","subject":"rocket|star|house|smiley|heart|car|tree|flower|sun|circle|square|triangle"} — draw shapes, drawings, and artwork in MS Paint or drawing canvas',
    schema={"subject": {"type": str, "required": True}},
    handler_name="do_draw",
    category="core",
))

REGISTRY.register(Capability(
    name="wait",
    description='{"do":"wait","seconds":0.5} — pause for UI transitions, animations, or page load (0.1 to 3.0s)',
    schema={"seconds": {"type": float, "required": False}},
    handler_name="do_wait",
    category="core",
))

REGISTRY.register(Capability(
    name="wait_window",
    description='{"do":"wait_window","title":"<app or window keyword>","timeout":2.5} — wait until target window appears and is focused',
    schema={"title": {"type": str, "required": True}, "timeout": {"type": float, "required": False}},
    handler_name="do_wait_window",
    category="core",
))

REGISTRY.register(Capability(
    name="ocr",
    description='{"do":"ocr","engine":"local|gemini","op":"copy|click","target":"<text to click or empty>"} — screen OCR',
    schema={"op": {"type": str, "required": True}, "target": {"type": str, "required": False}, "engine": {"type": str, "required": False}},
    handler_name="do_ocr",
    category="vision",
))

REGISTRY.register(Capability(
    name="gemini_vision",
    description='{"do":"gemini_vision","prompt":"<request>","op":"ocr|qa|click","target":"<optional target>"} — multimodal visual AI screen analysis',
    schema={"prompt": {"type": str, "required": True}, "op": {"type": str, "required": False}, "target": {"type": str, "required": False}},
    handler_name="do_gemini_vision",
    category="vision",
))

REGISTRY.register(Capability(
    name="say",
    description='{"do":"say","text":"<short confirmation summary>"} — speak a natural voice summary confirmation to the user',
    schema={"text": {"type": str, "required": True}},
    handler_name="do_say",
    category="dialogue",
))

REGISTRY.register(Capability(
    name="ask",
    description='{"do":"ask","question":"<question text>","context":"<context>"} — ask user to clarify when command is ambiguous',
    schema={"question": {"type": str, "required": True}, "context": {"type": str, "required": False}},
    handler_name="ask_user",
    category="dialogue",
))

REGISTRY.register(Capability(
    name="answer",
    description='{"do":"answer","text":"<conversational reply>"} — reply conversationally to user queries, greetings, or questions',
    schema={"text": {"type": str, "required": True}},
    handler_name="do_answer",
    category="dialogue",
))

REGISTRY.register(Capability(
    name="video_edit",
    description='{"do":"video_edit","op":"cut|ripple_delete|zoom_in|zoom_out|zoom_fit|auto_balance|cinema_nodes|match_shot|save_grade_mem|apply_grade_mem|serial_node|parallel_node|bypass_grade|switch_page|cancel_grade|grade_full_video","look":"<optional look>"} — DaVinci Resolve & Premiere Pro timeline operations',
    schema={"op": {"type": str, "required": True}},
    handler_name="do_video_edit",
    category="video",
))

REGISTRY.register(Capability(
    name="color_grade",
    description='{"do":"color_grade","look":"hollywood_kodak2383|bollywood_golden_hour|teal_orange|bleach_bypass|vintage_sepia|monochrome_high_contrast|cyberpunk_neon|blockbuster_warm|slog3_to_rec709|logc_to_rec709|dlog_to_rec709|iphone_log_to_rec709"} — 3D LUT generation and grading',
    schema={"look": {"type": str, "required": True}},
    handler_name="do_color_grade",
    category="video",
))

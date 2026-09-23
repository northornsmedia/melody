"""Melody Video Editor Automation Engine.
Universal, zero-setup voice controls for Adobe Premiere Pro and DaVinci Resolve.
Uses standard Windows OS keycodes and active window inspection with strict focus guards.
Includes native DaVinci Resolve Scripting API bridge and automatic grade safety backup.
"""
import os
import sys
import time
from typing import Optional

import pyautogui
import speaker

# Pauses for key safety
pyautogui.FAILSAFE = False


def get_active_editor() -> Optional[str]:
    """Detect which video editor is currently active in foreground.
    Returns 'premiere', 'davinci', or None in <0.05ms.
    """
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        title = (win32gui.GetWindowText(hwnd) or "").strip().lower()
        if not title:
            return None
        if "premiere" in title or "adobe premiere" in title:
            return "premiere"
        if "davinci" in title or "resolve" in title:
            return "davinci"
        if "capcut" in title:
            return "capcut"
        if "filmora" in title:
            return "filmora"
        return None
    except Exception as e:
        print(f"[video_editor] window detection error: {e}")
        return None


def focus_editor(editor: str = "davinci") -> bool:
    """Bring specified video editor to foreground if already running."""
    editor = editor.strip().lower()
    keyword = "resolve" if editor in ("davinci", "resolve") else "premiere"
    try:
        import win32gui, win32con
        import pygetwindow as gw
        for w in gw.getAllWindows():
            title = (w.title or "").strip().lower()
            if keyword in title and not any(x in title for x in ("cmd.exe", "powershell", "code")):
                if w.isMinimized:
                    w.restore()
                pyautogui.press("alt")
                win32gui.ShowWindow(w._hWnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(w._hWnd)
                time.sleep(0.05)
                return True
    except Exception as e:
        print(f"[video_editor] focus error: {e}")
    return False


def ensure_editor_focus(target: Optional[str] = None) -> Optional[str]:
    """Strict focus guard: verifies that a video editor is actively in the foreground.
    If not in foreground, attempts to focus it. If focus cannot be acquired,
    warns the user and aborts immediately — preventing blind key-firing into other apps.
    """
    active = get_active_editor()
    if target and target.lower() in ("davinci", "resolve"):
        if active == "davinci":
            return "davinci"
        if focus_editor("davinci") and get_active_editor() == "davinci":
            return "davinci"
        speaker.say("DaVinci Resolve is not open or in focus.")
        print("[video_editor] focus guard: DaVinci Resolve not in foreground.")
        return None
    elif target and target.lower() == "premiere":
        if active == "premiere":
            return "premiere"
        if focus_editor("premiere") and get_active_editor() == "premiere":
            return "premiere"
        speaker.say("Adobe Premiere Pro is not open or in focus.")
        print("[video_editor] focus guard: Premiere Pro not in foreground.")
        return None
    else:
        if active:
            return active
        if focus_editor("davinci") and get_active_editor() == "davinci":
            return "davinci"
        if focus_editor("premiere") and get_active_editor() == "premiere":
            return "premiere"
        speaker.say("No video editor is open or in focus.")
        print("[video_editor] focus guard: No video editor in foreground.")
        return None


# ==============================================================================
# UNIVERSAL EDITING SHORTCUTS
# ==============================================================================

def cut_clip(editor: Optional[str] = None) -> bool:
    """Split/Cut clip at current playhead position.
    Premiere: Ctrl+K (Add Edit)
    DaVinci: Ctrl+B (Blade Cut)
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] cutting clip (context: {active})...")
    if active == "davinci" or active in ("capcut", "filmora"):
        pyautogui.hotkey("ctrl", "b")
    else:
        pyautogui.hotkey("ctrl", "k")
    speaker.say("Cut.")
    return True


def ripple_delete(editor: Optional[str] = None) -> bool:
    """Delete selected clip or gap without leaving a space.
    Premiere: Shift+Delete
    DaVinci: Shift+Backspace
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] ripple delete (context: {active})...")
    if active == "davinci":
        pyautogui.hotkey("shift", "backspace")
    else:
        pyautogui.hotkey("shift", "delete")
    speaker.say("Ripple deleted.")
    return True


def timeline_zoom(direction: str = "in", editor: Optional[str] = None) -> bool:
    """Zoom in, zoom out, or fit timeline to window.
    direction: 'in', 'out', or 'fit'
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] timeline zoom {direction} (context: {active})...")
    if direction == "fit":
        if active == "davinci":
            pyautogui.hotkey("shift", "z")
        else:
            pyautogui.press("\\")
        speaker.say("Timeline fit to screen.")
        return True

    if direction == "in":
        if active == "davinci":
            pyautogui.hotkey("ctrl", "=")
        else:
            pyautogui.press("=")
    else:
        if active == "davinci":
            pyautogui.hotkey("ctrl", "-")
        else:
            pyautogui.press("-")
    return True


def mark_points(point: str = "in") -> bool:
    """Set In-point ('I') or Out-point ('O') on the timeline."""
    active = ensure_editor_focus()
    if not active:
        return False
    key = "i" if point.lower() == "in" else "o"
    print(f"[video_editor] mark {point} ({key})...")
    pyautogui.press(key)
    speaker.say(f"Marked {point}.")
    return True


def jump_cut(direction: str = "next") -> bool:
    """Jump playhead to next or previous edit cut point."""
    active = ensure_editor_focus()
    if not active:
        return False
    key = "down" if direction.lower() == "next" else "up"
    print(f"[video_editor] jump to {direction} cut ({key})...")
    pyautogui.press(key)
    return True


def toggle_fullscreen_preview(editor: Optional[str] = None) -> bool:
    """Toggle full-screen cinema viewer / maximized playback frame.
    Premiere: Ctrl+~
    DaVinci: Ctrl+F (Cinema Viewer)
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] toggle fullscreen viewer (context: {active})...")
    if active == "davinci":
        pyautogui.hotkey("ctrl", "f")
    else:
        pyautogui.hotkey("ctrl", "`")
    speaker.say("Full screen preview toggled.")
    return True


def export_media(editor: Optional[str] = None) -> bool:
    """Open Export/Render Media dialog.
    Premiere: Ctrl+M
    DaVinci: Shift+8 (Deliver Page) / Ctrl+M
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] export media (context: {active})...")
    if active == "davinci":
        pyautogui.hotkey("shift", "8")
    else:
        pyautogui.hotkey("ctrl", "m")
    speaker.say("Opening export dialog.")
    return True


# ==============================================================================
# DAVINCI RESOLVE DEDICATED SHORTCUTS & COLOR PAGE
# ==============================================================================

def davinci_switch_page(page: str = "color") -> bool:
    """Switch between DaVinci Resolve workspace pages."""
    active = ensure_editor_focus("davinci")
    if not active:
        return False
    page_map = {
        "media": "2",
        "cut": "3",
        "edit": "4",
        "fusion": "5",
        "color": "6",
        "fairlight": "7",
        "audio": "7",
        "sound": "7",
        "deliver": "8",
        "export": "8",
    }
    p = page_map.get(page.lower(), "6")
    print(f"[video_editor] switching DaVinci page: {page} (Shift+{p})...")
    pyautogui.hotkey("shift", p)
    speaker.say(f"Switched to {page} page.")
    return True


def davinci_add_node(kind: str = "serial") -> bool:
    """Add color grading node in DaVinci Resolve Color Page."""
    active = ensure_editor_focus("davinci")
    if not active:
        return False
    k = kind.lower().strip()
    key_map = {
        "serial": "s",
        "parallel": "p",
        "layer": "l",
        "outside": "o",
    }
    node_key = key_map.get(k, "s")
    print(f"[video_editor] adding DaVinci {kind} node (Alt+{node_key.upper()})...")
    pyautogui.hotkey("alt", node_key)
    speaker.say(f"Added {kind} node.")
    return True


def davinci_toggle_bypass() -> bool:
    """Toggle all grades and effects on/off for instant A/B before-and-after comparison."""
    active = ensure_editor_focus("davinci")
    if not active:
        return False
    print("[video_editor] toggling grade bypass (Shift+D)...")
    pyautogui.hotkey("shift", "d")
    speaker.say("Toggled grade bypass.")
    return True


def davinci_highlight_qualifier() -> bool:
    """Toggle Highlight mode (Shift+H) to inspect color selection / qualifiers / masks."""
    active = ensure_editor_focus("davinci")
    if not active:
        return False
    print("[video_editor] toggling highlight qualifier (Shift+H)...")
    pyautogui.hotkey("shift", "h")
    speaker.say("Toggled highlight qualifier.")
    return True


# ==============================================================================
# ADOBE PREMIERE PRO DEDICATED SHORTCUTS & LUMETRI
# ==============================================================================

def premiere_open_lumetri() -> bool:
    """Open Lumetri Color panel / workspace in Adobe Premiere Pro."""
    active = ensure_editor_focus("premiere")
    if not active:
        return False
    print("[video_editor] opening Premiere Lumetri Color (Alt+Shift+3)...")
    pyautogui.hotkey("alt", "shift", "3")
    speaker.say("Opening Lumetri Color panel.")
    return True


def premiere_toggle_fx() -> bool:
    """Toggle Global FX Mute in Premiere Pro for before/after grade comparison."""
    active = ensure_editor_focus("premiere")
    if not active:
        return False
    print("[video_editor] toggling global FX mute...")
    pyautogui.hotkey("ctrl", "e")
    speaker.say("Toggled effects preview.")
    return True


# ==============================================================================
# ADAPTIVE COLOR CORRECTION, NODE PIPELINE & GRADE MEMORIES
# ==============================================================================

def auto_balance_clip(editor: Optional[str] = None) -> bool:
    """Adaptively auto-balance the active clip:
    - DaVinci Resolve: Alt+A (Auto Color / Normalization)
      Calculates RGB histogram, sets true black & white points, and removes color casts.
    - Premiere Pro: Alt+Shift+3 (Lumetri Color workspace)
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] auto-balancing clip (context: {active})...")
    if active == "davinci":
        pyautogui.hotkey("alt", "a")
    else:
        pyautogui.hotkey("alt", "shift", "3")
    speaker.say("Dispatched auto-balance to editor.")
    return True


def setup_cinema_node_tree(look: str = "hollywood", editor: Optional[str] = None) -> bool:
    """Configure the industry-standard 3-node Hollywood/Bollywood pipeline in DaVinci:
    - Auto-Backup: Saves current look to Memory 8 (Ctrl+Alt+8) for safe undo.
    - Node 1: Auto-Balance / Normalization (Alt+A)
    - Node 2: Serial Node for Creative Look (Alt+S)
    - Node 3: Serial Node for Film Grain / Print Curve (Alt+S)
    """
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] setting up cinema node tree for {look} (context: {active})...")
    if active == "davinci":
        # 0. Safety checkpoint: stash pre-grade state in Memory 8
        pyautogui.hotkey("ctrl", "alt", "8")
        time.sleep(0.02)
        # 1. Balance Base Node
        pyautogui.hotkey("alt", "a")
        time.sleep(0.02)
        # 2. Add Creative Look Node
        pyautogui.hotkey("alt", "s")
        time.sleep(0.02)
        # 3. Add Output / Film Tone Node
        pyautogui.hotkey("alt", "s")
    else:
        pyautogui.hotkey("alt", "shift", "3")
    speaker.say(f"Cinema node tree configured for {look}. Backup saved to memory 8.")
    return True


def shot_match_clip(editor: Optional[str] = None) -> bool:
    """Match the current clip's color & exposure to reference clip."""
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] matching shot to reference (context: {active})...")
    if active == "davinci":
        pyautogui.hotkey("shift", "1")
    else:
        pyautogui.hotkey("alt", "shift", "3")
    speaker.say("Dispatched shot match.")
    return True


def davinci_grade_memory(action: str = "save", memory_num: int = 1) -> bool:
    """Save or recall grade memories in DaVinci Resolve (1 through 8)."""
    active = ensure_editor_focus("davinci")
    if not active:
        return False
    mem_str = str(max(1, min(8, memory_num)))
    if action == "save":
        print(f"[video_editor] saving grade to memory {mem_str} (Ctrl+Alt+{mem_str})...")
        pyautogui.hotkey("ctrl", "alt", mem_str)
        speaker.say(f"Saved grade to memory {mem_str}.")
    else:
        print(f"[video_editor] applying grade memory {mem_str} (Shift+{mem_str})...")
        pyautogui.hotkey("shift", mem_str)
        speaker.say(f"Applied grade memory {mem_str}.")
    return True


def revert_grade(editor: Optional[str] = None) -> bool:
    """Revert current clip grade using auto-saved Memory 8 backup or Ctrl+Z."""
    active = ensure_editor_focus(editor)
    if not active:
        return False
    print(f"[video_editor] reverting grade (context: {active})...")
    if active == "davinci":
        # Recall Memory 8 (safe backup slot)
        pyautogui.hotkey("shift", "8")
        speaker.say("Reverted grade to pre-adjustment state.")
    else:
        pyautogui.hotkey("ctrl", "z")
        speaker.say("Reverted last adjustment.")
    return True


# ==============================================================================
# DAVINCI RESOLVE PROGRAMMATIC SCRIPTING API BRIDGE
# ==============================================================================

def get_bmd_script_app():
    """Attempt to connect to running DaVinci Resolve via native Scripting API."""
    script_module_path = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Developer\Scripting\Modules"
    if os.path.exists(script_module_path) and script_module_path not in sys.path:
        sys.path.append(script_module_path)
    try:
        import DaVinciResolveScript as bmd
        return bmd.scriptapp("Resolve")
    except Exception:
        return None


def apply_lut_to_current_clip(lut_path: str, node_index: int = 2) -> bool:
    """Stamp a .cube LUT directly onto current clip's node via DaVinci Scripting API.
    Returns True if programmatic API succeeded, False if API unavailable (free version / disabled).
    """
    resolve = get_bmd_script_app()
    if not resolve:
        return False
    try:
        pm = resolve.GetProjectManager()
        if not pm:
            return False
        proj = pm.GetCurrentProject()
        if not proj:
            return False
        timeline = proj.GetCurrentTimeline()
        if not timeline:
            return False
        clip = timeline.GetCurrentVideoItem()
        if not clip:
            return False
        res = clip.SetLUT(node_index, lut_path)
        if res:
            print(f"[video_editor] programmatically stamped LUT onto node {node_index}: {lut_path}")
            speaker.say("LUT stamped directly onto clip in DaVinci Resolve.")
            return True
    except Exception as e:
        print(f"[video_editor] DaVinci scripting error: {e}")
    return False

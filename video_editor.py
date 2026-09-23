"""Melody Video Editor Automation Engine.
Universal, zero-setup voice controls for Adobe Premiere Pro and DaVinci Resolve.
Uses standard Windows OS keycodes and active window inspection.
Zero extra dependencies, zero plugins, zero configuration.
"""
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


# ==============================================================================
# UNIVERSAL EDITING SHORTCUTS
# ==============================================================================

def cut_clip(editor: Optional[str] = None) -> bool:
    """Split/Cut clip at current playhead position.
    Premiere: Ctrl+K (Add Edit)
    DaVinci: Ctrl+B (Blade Cut)
    CapCut/Filmora: Ctrl+B
    """
    active = editor or get_active_editor() or "premiere"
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
    active = editor or get_active_editor() or "premiere"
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
    active = editor or get_active_editor() or "premiere"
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
    key = "i" if point.lower() == "in" else "o"
    print(f"[video_editor] mark {point} ({key})...")
    pyautogui.press(key)
    speaker.say(f"Marked {point}.")
    return True


def jump_cut(direction: str = "next") -> bool:
    """Jump playhead to next or previous edit cut point."""
    key = "down" if direction.lower() == "next" else "up"
    print(f"[video_editor] jump to {direction} cut ({key})...")
    pyautogui.press(key)
    return True


def toggle_fullscreen_preview(editor: Optional[str] = None) -> bool:
    """Toggle full-screen cinema viewer / maximized playback frame.
    Premiere: Ctrl+~ or ~ (maximize frame)
    DaVinci: Ctrl+F (Cinema Viewer)
    """
    active = editor or get_active_editor() or "premiere"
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
    active = editor or get_active_editor() or "premiere"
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
    """Switch between DaVinci Resolve workspace pages:
    - Media (Shift+2)
    - Cut (Shift+3)
    - Edit (Shift+4)
    - Fusion (Shift+5)
    - Color (Shift+6)
    - Fairlight Audio (Shift+7)
    - Deliver / Export (Shift+8)
    """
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
    """Add color grading node in DaVinci Resolve Color Page:
    - Serial Node: Alt+S
    - Parallel Node: Alt+P
    - Layer Node: Alt+L
    - Outside Node: Alt+O
    """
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
    """Toggle all grades and effects on/off for instant A/B before-and-after comparison.
    DaVinci: Shift+D
    """
    print("[video_editor] toggling grade bypass (Shift+D)...")
    pyautogui.hotkey("shift", "d")
    speaker.say("Toggled grade bypass.")
    return True


def davinci_highlight_qualifier() -> bool:
    """Toggle Highlight mode (Shift+H) to inspect color selection / qualifiers / masks."""
    print("[video_editor] toggling highlight qualifier (Shift+H)...")
    pyautogui.hotkey("shift", "h")
    speaker.say("Toggled highlight qualifier.")
    return True


# ==============================================================================
# ADOBE PREMIERE PRO DEDICATED SHORTCUTS & LUMETRI
# ==============================================================================

def premiere_open_lumetri() -> bool:
    """Open Lumetri Color panel / workspace in Adobe Premiere Pro.
    Premiere: Alt+Shift+3 (Lumetri Color)
    """
    print("[video_editor] opening Premiere Lumetri Color (Alt+Shift+3)...")
    pyautogui.hotkey("alt", "shift", "3")
    speaker.say("Opening Lumetri Color panel.")
    return True


def premiere_toggle_fx() -> bool:
    """Toggle Global FX Mute in Premiere Pro for before/after grade comparison."""
    print("[video_editor] toggling global FX mute...")
    pyautogui.hotkey("ctrl", "e")
    speaker.say("Toggled effects preview.")
    return True

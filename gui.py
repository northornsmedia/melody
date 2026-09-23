"""Melody card — small always-on-top overlay.
Idle: green dot + "melody active". Speaking: orange dot + "listening...".
Working: blue dot + action text. Stays above every window. Drag to move, X to quit.
Designed with Apple design language (SF typography hierarchy, clean dark surfaces, no glassmorphism).
Displays host computer OS build number.
Thread-safe: engines call ui.update(state, text) from any thread; Tk runs in main thread.
"""
import platform
import queue
import sys
import tkinter as tk
import winreg

STATES = {
    "idle": ("#30d158", "melody active"),
    "listening": ("#ff9f0a", "listening..."),
    "working": ("#2997ff", "working..."),
    "speaking": ("#bf5af2", "melody speaking..."),
    "error": ("#ff453a", "mic error"),
}

W, H = 320, 108


def get_computer_build_info() -> str:
    """Detect and return host computer OS and build number for display."""
    try:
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
        b = sys.getwindowsversion().build
        w = "Windows 11" if b >= 22000 else "Windows 10"
        return f"{w} • Build {b}"
    except Exception:
        return f"Build {platform.version()}"


def _get_best_font(family_prefs, size=10, weight="normal"):
    try:
        import tkinter.font as tkfont
        installed = set(tkfont.families())
        for f in family_prefs:
            if f in installed:
                return (f, size, weight)
    except Exception:
        pass
    return ("Segoe UI", size, weight)


def font_display(size=11, weight="bold"):
    return _get_best_font(["SF Pro Display", "SF Pro", "Helvetica Neue", "Segoe UI Variable Display", "Segoe UI"], size, weight)


def font_text(size=8, weight="normal"):
    return _get_best_font(["SF Pro Text", "SF Pro", "Helvetica Neue", "Segoe UI Variable Text", "Segoe UI"], size, weight)


def font_mono(size=7, weight="normal"):
    return _get_best_font(["SF Mono", "Menlo", "Cascadia Code", "Consolas"], size, weight)


class CardUI:
    def __init__(self):
        self.q = queue.Queue()
        self.root = None
        self._dot = None
        self._title = None
        self._sub = None
        self._dot_color = None
        self._drag = None

    # called from STT threads
    def update(self, state, text=""):
        try:
            self.q.put_nowait((state, text))
        except Exception:
            pass

    def _build(self):
        r = tk.Tk()
        self.root = r
        r.overrideredirect(True)          # borderless card
        r.attributes("-topmost", True)    # above every window
        r.configure(bg="#0d0e12")
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        r.geometry(f"{W}x{H}+{sw - W - 20}+{sh - H - 70}")

        outer = tk.Frame(r, bg="#232738", padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        card = tk.Frame(outer, bg="#161822")
        card.pack(fill="both", expand=True)

        self._dot = tk.Canvas(card, width=16, height=16, bg="#161822",
                              highlightthickness=0)
        self._dot.place(x=12, y=14)
        self._dot_color = self._dot.create_oval(2, 2, 14, 14, fill="#30d158",
                                                outline="")

        self._title = tk.Label(card, text="melody active", fg="#ffffff",
                               bg="#161822", font=font_display(11, "bold"),
                               anchor="w")
        self._title.place(x=34, y=11, width=230, height=22)

        self._sub = tk.Label(card, text="say 'melody ...' to command",
                             fg="#8b90a0", bg="#161822", font=font_text(9, "normal"),
                             anchor="w", justify="left", wraplength=280)
        self._sub.place(x=14, y=38, width=290, height=38)

        # Host Computer OS Build Info
        host_str = f"💻 {get_computer_build_info()}"
        self._build_lbl = tk.Label(card, text=host_str, fg="#525866",
                                   bg="#161822", font=font_mono(7, "normal"),
                                   anchor="w")
        self._build_lbl.place(x=14, y=82, width=260, height=18)

        phone_btn = tk.Label(card, text="📱", fg="#8b90a0", bg="#161822",
                             font=font_text(10, "normal"), cursor="hand2")
        phone_btn.place(x=W - 46, y=8, width=18, height=16)

        def _open_phone(e):
            try:
                import threading
                from portable_remote import launch_remote_gui
                threading.Thread(target=launch_remote_gui, daemon=True).start()
            except Exception as err:
                print(f"[gui] open phone remote error: {err}")

        phone_btn.bind("<Button-1>", _open_phone)

        close = tk.Label(card, text="\u2715", fg="#6e7382", bg="#161822",
                         font=font_text(10, "normal"), cursor="hand2")
        close.place(x=W - 24, y=8, width=16, height=16)
        close.bind("<Button-1>", lambda e: self.close())

        for w in (card, self._title, self._sub, self._build_lbl):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        r.after(120, self._poll)

    def _drag_start(self, e):
        self._drag = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y())

    def _drag_move(self, e):
        if not self._drag:
            return
        x0, y0, wx, wy = self._drag
        self.root.geometry(f"+{wx + e.x_root - x0}+{wy + e.y_root - y0}")

    def _poll(self):
        try:
            while True:
                state, text = self.q.get_nowait()
                color, default = STATES.get(state, STATES["idle"])
                self._dot.itemconfig(self._dot_color, fill=color)
                self._title.config(text=default)
                if text:
                    short = text if len(text) <= 90 else text[:87] + "..."
                    self._sub.config(text=short)
                elif state == "idle":
                    self._sub.config(text="say 'melody ...' to command")
                elif state == "listening":
                    self._sub.config(text="speak now...")
                elif state == "speaking":
                    self._sub.config(text="melody speaking...")
        except queue.Empty:
            pass
        if self.root is not None:
            self.root.after(120, self._poll)

    def close(self):
        try:
            if self.root is not None:
                self.root.destroy()
        finally:
            self.root = None
            import os
            os._exit(0)

    def run(self):
        self._build()
        self.root.mainloop()


class NullUI:
    def update(self, *a, **k):
        pass


_ACTIVE_UI = None


def set_active_ui(ui):
    global _ACTIVE_UI
    _ACTIVE_UI = ui


def update_status(state, text=""):
    """Update active card UI from any engine/thread safely."""
    global _ACTIVE_UI
    if _ACTIVE_UI and hasattr(_ACTIVE_UI, "update"):
        try:
            _ACTIVE_UI.update(state, text)
        except Exception:
            pass

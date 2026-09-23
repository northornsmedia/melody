"""Melody card — small always-on-top overlay.
Idle: green dot + "melody active". Speaking: orange dot + "listening...".
Working: blue dot + action text. Stays above every window. Drag to move, X to quit.
Thread-safe: engines call ui.update(state, text) from any thread; Tk runs in main thread.
"""
import queue
import tkinter as tk

STATES = {
    "idle": ("#3ddc84", "melody active"),
    "listening": ("#ffb020", "listening..."),
    "working": ("#4aa8ff", "working..."),
    "speaking": ("#c084fc", "melody speaking..."),
    "error": ("#ff5a5a", "mic error"),
}

W, H = 300, 96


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
        r.attributes("-alpha", 0.96)
        r.configure(bg="#1d2127")
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        r.geometry(f"{W}x{H}+{sw - W - 20}+{sh - H - 70}")

        outer = tk.Frame(r, bg="#2b3138", padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        card = tk.Frame(outer, bg="#1d2127")
        card.pack(fill="both", expand=True, padx=1, pady=1)

        self._dot = tk.Canvas(card, width=18, height=18, bg="#1d2127",
                              highlightthickness=0)
        self._dot.place(x=12, y=14)
        self._dot_color = self._dot.create_oval(3, 3, 15, 15, fill="#3ddc84",
                                                outline="")

        self._title = tk.Label(card, text="melody active", fg="#ffffff",
                               bg="#1d2127", font=("Segoe UI", 11, "bold"),
                               anchor="w")
        self._title.place(x=36, y=10, width=220, height=22)

        self._sub = tk.Label(card, text="say 'melody ...' to command",
                             fg="#9aa3ad", bg="#1d2127", font=("Segoe UI", 8),
                             anchor="w", justify="left", wraplength=250)
        self._sub.place(x=14, y=42, width=272, height=44)

        close = tk.Label(card, text="\u2715", fg="#6b7280", bg="#1d2127",
                         font=("Segoe UI", 9), cursor="hand2")
        close.place(x=W - 26, y=6, width=18, height=18)
        close.bind("<Button-1>", lambda e: self.close())

        for w in (card, self._title, self._sub):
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

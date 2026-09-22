"""Standalone GUI entry point for Melody Phone Remote.
Opens a sleek, modern Windows desktop card with the custom Melody logo,
in-app QR code, connection link, and status ticker (no black terminal window!).
"""
import ctypes
import io
import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser
import tkinter as tk
from PIL import Image, ImageTk

# Signal to phone_server that we're in GUI mode so it doesn't try to pop up external photo viewer
os.environ["MELODY_GUI"] = "1"


def _enable_dark_title_bar(window):
    """Enable Windows 10/11 immersive dark mode on the native window title bar."""
    try:
        window.update()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Windows 11 / Windows 10 20H1+)
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(value), ctypes.sizeof(value)
        )
    except Exception:
        pass


def _enable_high_dpi():
    """Make the application crisp on high-DPI displays."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class MelodyRemoteApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Melody Phone Remote")
        self.root.configure(bg="#09090b")
        self.root.resizable(False, False)

        # Center window on screen
        win_w, win_h = 420, 620
        scr_w = self.root.winfo_screenwidth()
        scr_h = self.root.winfo_screenheight()
        pos_x = max(50, (scr_w - win_w) // 2)
        pos_y = max(50, (scr_h - win_h) // 2 - 30)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")

        self.server_holder = None
        self.current_url = ""
        self.server_port = int(os.environ.get("MELODY_PORT", "8080"))
        self.is_running = True
        self.qr_photo = None
        self.logo_photo = None

        self._apply_app_icon()
        self._build_ui()
        self._start_server_thread()
        self._start_status_poller()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _apply_app_icon(self):
        """Set application and taskbar icons."""
        # Try finding .ico file
        ico_candidates = [
            os.path.join(getattr(sys, "_MEIPASS", ""), "melody_logo.ico") if hasattr(sys, "_MEIPASS") else None,
            os.path.join(os.path.dirname(sys.executable), "melody_logo.ico") if getattr(sys, "frozen", False) else None,
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "melody_logo.ico"),
        ]
        for p in ico_candidates:
            if p and os.path.exists(p):
                try:
                    self.root.iconbitmap(p)
                    break
                except Exception:
                    pass

        # Load PhotoImage icon for window
        try:
            from melody_logo_data import LOGO_PNG_BYTES
            img = Image.open(io.BytesIO(LOGO_PNG_BYTES))
            self.icon_photo = ImageTk.PhotoImage(img.resize((32, 32), Image.Resampling.LANCZOS))
            self.root.iconphoto(True, self.icon_photo)
        except Exception:
            pass

    def _build_ui(self):
        container = tk.Frame(self.root, bg="#09090b", padx=20, pady=16)
        container.pack(fill=tk.BOTH, expand=True)

        # 1. Header with Logo & Brand
        header_frame = tk.Frame(container, bg="#09090b")
        header_frame.pack(fill=tk.X, pady=(0, 10))

        # Logo image
        try:
            from melody_logo_data import LOGO_PNG_BYTES
            logo_img = Image.open(io.BytesIO(LOGO_PNG_BYTES)).resize((44, 44), Image.Resampling.LANCZOS)
            self.logo_photo = ImageTk.PhotoImage(logo_img)
            logo_lbl = tk.Label(header_frame, image=self.logo_photo, bg="#09090b")
            logo_lbl.pack(side=tk.LEFT, padx=(0, 12))
        except Exception:
            pass

        title_box = tk.Frame(header_frame, bg="#09090b")
        title_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        title_lbl = tk.Label(
            title_box,
            text="Melody Remote",
            font=("Segoe UI", 16, "bold"),
            fg="#ffffff",
            bg="#09090b",
            anchor="w",
        )
        title_lbl.pack(fill=tk.X)

        sub_lbl = tk.Label(
            title_box,
            text="Autonomous AI Voice Copilot",
            font=("Segoe UI", 9),
            fg="#71717a",
            bg="#09090b",
            anchor="w",
        )
        sub_lbl.pack(fill=tk.X)

        # 2. Status Pill
        self.status_pill = tk.Label(
            container,
            text="● Initializing secure bridge...",
            font=("Segoe UI", 9, "bold"),
            fg="#27b9fc",
            bg="#102331",
            padx=12,
            pady=4,
            relief=tk.FLAT,
        )
        self.status_pill.pack(pady=(0, 12))

        # 3. QR Code Card
        self.qr_card = tk.Frame(container, bg="#ffffff", padx=12, pady=12)
        self.qr_card.pack(pady=(0, 8))

        self.qr_label = tk.Label(
            self.qr_card,
            text="Generating QR Code...",
            font=("Segoe UI", 10),
            fg="#555555",
            bg="#ffffff",
            width=26,
            height=13,
        )
        self.qr_label.pack()

        scan_hint = tk.Label(
            container,
            text="Scan with your phone camera to connect",
            font=("Segoe UI", 9),
            fg="#a1a1aa",
            bg="#09090b",
        )
        scan_hint.pack(pady=(0, 12))

        # 4. Link & Quick Actions
        link_card = tk.Frame(container, bg="#18181b", padx=12, pady=10)
        link_card.pack(fill=tk.X, pady=(0, 12))

        self.url_var = tk.StringVar(value="Waiting for secure link...")
        self.url_entry = tk.Entry(
            link_card,
            textvariable=self.url_var,
            font=("Consolas", 9),
            fg="#27b9fc",
            bg="#09090b",
            readonlybackground="#09090b",
            relief=tk.FLAT,
            state="readonly",
        )
        self.url_entry.pack(fill=tk.X, pady=(0, 8), ipady=3)

        btn_row = tk.Frame(link_card, bg="#18181b")
        btn_row.pack(fill=tk.X)

        self.copy_btn = tk.Button(
            btn_row,
            text="📋 Copy Link",
            font=("Segoe UI", 9, "bold"),
            fg="#ffffff",
            bg="#27b9fc",
            activebackground="#0284c7",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            cursor="hand2",
            padx=12,
            pady=4,
            command=self.copy_link,
        )
        self.copy_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        self.open_btn = tk.Button(
            btn_row,
            text="🌐 Open on PC",
            font=("Segoe UI", 9),
            fg="#e4e4e7",
            bg="#27272a",
            activebackground="#3f3f46",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            cursor="hand2",
            padx=12,
            pady=4,
            command=self.open_browser,
        )
        self.open_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        # 5. Live Activity Bar
        activity_frame = tk.Frame(container, bg="#121215", padx=10, pady=6)
        activity_frame.pack(fill=tk.X, side=tk.BOTTOM)

        self.activity_lbl = tk.Label(
            activity_frame,
            text="Activity: Ready for commands from phone",
            font=("Segoe UI", 8),
            fg="#71717a",
            bg="#121215",
            anchor="w",
        )
        self.activity_lbl.pack(fill=tk.X)

    def _start_server_thread(self):
        """Start the phone bridge server in background."""
        from phone_server import start_server_async

        def _on_ready(local_url, public_url, port):
            target_url = public_url if public_url else local_url
            self.root.after(0, lambda: self._update_connection_ready(target_url))

        self.server_holder = start_server_async(port=self.server_port, on_ready=_on_ready)

    def _update_connection_ready(self, target_url):
        self.current_url = target_url
        self.url_var.set(target_url)
        self.status_pill.config(
            text="● Bridge Online (Ready to Control)",
            fg="#4ade80",
            bg="#0d2417",
        )
        self._render_qr(target_url)

    def _render_qr(self, url):
        try:
            import qrcode
            qr = qrcode.QRCode(box_size=5, border=2)
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
            img = img.resize((210, 210), Image.Resampling.NEAREST)
            self.qr_photo = ImageTk.PhotoImage(img)
            self.qr_label.config(image=self.qr_photo, text="", width=210, height=210)
        except Exception as e:
            self.qr_label.config(text=f"QR Error: {e}")

    def copy_link(self):
        if self.current_url:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.current_url)
            self.copy_btn.config(text="✓ Copied!", bg="#16a34a")
            self.root.after(2000, lambda: self.copy_btn.config(text="📋 Copy Link", bg="#27b9fc"))

    def open_browser(self):
        if self.current_url:
            webbrowser.open(self.current_url)

    def _start_status_poller(self):
        def _poll():
            if not self.is_running:
                return
            try:
                url = f"http://127.0.0.1:{self.server_port}/api/status"
                req = urllib.request.Request(url, headers={"User-Agent": "MelodyGUI/1.0"})
                with urllib.request.urlopen(req, timeout=0.8) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        last_cmd = data.get("last_command", "None")
                        if last_cmd and last_cmd != "None":
                            self.activity_lbl.config(
                                text=f"Last Command: {last_cmd[:45]}",
                                fg="#38bdf8",
                            )
            except Exception:
                pass
            if self.is_running:
                self.root.after(1400, _poll)

        self.root.after(2000, _poll)

    def on_close(self):
        self.is_running = False
        try:
            if self.server_holder:
                srv = self.server_holder.get("server")
                if srv:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
                proc = self.server_holder.get("tunnel_proc")
                if proc:
                    proc.terminate()
        except Exception:
            pass
        self.root.destroy()


def main():
    test_cmd = os.environ.get("MELODY_TEST_CMD")
    test_cmd_idx = -1
    for idx, arg in enumerate(sys.argv):
        if arg == "--test-cmd" or arg.startswith("--test-cmd"):
            test_cmd_idx = idx
            break
    if test_cmd_idx != -1:
        cmd_args = sys.argv[test_cmd_idx + 1:]
        test_cmd = " ".join(cmd_args) if cmd_args else "chrome kholo"

    if test_cmd:
        cmd = test_cmd.strip()
        log_path = r"c:\Users\User\melody\smoke_test_result.txt"
        def _write_log(txt):
            try:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(txt + "\n")
                    f.flush()
            except Exception:
                pass

        _write_log(f"[smoke-test] ENTERED test_cmd={cmd!r} argv={sys.argv!r}")
        try:
            import actions
            res = actions.parse_and_run(cmd)
            _write_log(f"[smoke-test] command={cmd!r} result={res}")
            code = 0 if res else 1
        except Exception as e:
            _write_log(f"[smoke-test] exception={e!r}")
            code = 2
        os._exit(code)
    _enable_high_dpi()
    root = tk.Tk()
    _enable_dark_title_bar(root)
    app = MelodyRemoteApp(root)
    root.mainloop()


main()

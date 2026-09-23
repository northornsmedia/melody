"""Standalone GUI entry point for Melody Phone Remote.
Opens a sleek, modern desktop card with the custom Melody logo,
in-app rounded QR code, connection link, host computer build info, and status ticker.
Built with CustomTkinter for true continuous corner radii, Apple dark mode aesthetics,
and smooth responsive interactions (no square 90s Tkinter frames, no tacky glassmorphism).
"""
import ctypes
import io
import json
import os
import platform
import sys
import threading
import time

# Console attach shim for frozen GUI exes: enables CLI flags/redirection and safe stdout
if sys.stdout is None or sys.stderr is None:
    try:
        if ctypes.windll.kernel32.AttachConsole(-1):
            if sys.stdout is None:
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            if sys.stderr is None:
                sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")
    except Exception:
        pass
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()
import urllib.request
import webbrowser
import winreg
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

# Signal to phone_server that we're in GUI mode so it doesn't try to pop up external photo viewer
os.environ["MELODY_GUI"] = "1"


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
            try:
                disp, _ = winreg.QueryValueEx(k, "DisplayVersion")
            except Exception:
                disp = ""
            try:
                prod, _ = winreg.QueryValueEx(k, "ProductName")
                if build_num >= 22000:
                    prod = prod.replace("Windows 10", "Windows 11")
            except Exception:
                prod = "Windows 11" if build_num >= 22000 else "Windows 10"
            tag = f" {disp}" if disp else ""
            return f"{prod}{tag} | Build {full_build}"
    except Exception:
        pass
    try:
        b = sys.getwindowsversion().build
        w = "Windows 11" if b >= 22000 else "Windows 10"
        return f"{w} | Build {b}"
    except Exception:
        return f"Host OS Build {platform.version()}"


def _enable_dark_title_bar(window):
    """Enable Windows 10/11 immersive dark mode on the native window title bar."""
    try:
        window.update()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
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
    def __init__(self, root: ctk.CTk):
        self.root = root
        self.root.title("Melody Remote")
        self.root.geometry("430x680")
        self.root.resizable(False, False)
        self.root.configure(fg_color="#0e0f12")

        # Center window on screen
        win_w, win_h = 430, 680
        scr_w = self.root.winfo_screenwidth()
        scr_h = self.root.winfo_screenheight()
        pos_x = max(50, (scr_w - win_w) // 2)
        pos_y = max(50, (scr_h - win_h) // 2 - 30)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")

        self.server_holder = None
        self.current_url = ""
        self.server_port = int(os.environ.get("MELODY_PORT", "8080"))
        self.is_running = True
        self.qr_ctk_image = None
        self.logo_ctk_image = None

        self._apply_app_icon()
        self._build_ui()
        self._start_server_thread()
        self._start_status_poller()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _apply_app_icon(self):
        """Set application and taskbar icons."""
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

    def _build_ui(self):
        # 1. Main Floating Card with Apple Squircle Geometry
        card = ctk.CTkFrame(
            self.root,
            corner_radius=20,
            fg_color="#18181b",
            border_width=1,
            border_color="#27272a",
        )
        card.pack(fill="both", expand=True, padx=16, pady=16)

        # 2. Header with Logo & Brand
        header = ctk.CTkFrame(card, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 10))

        # Logo image
        try:
            from melody_logo_data import LOGO_PNG_BYTES
            img = Image.open(io.BytesIO(LOGO_PNG_BYTES)).resize((44, 44), Image.Resampling.LANCZOS)
            self.logo_ctk_image = ctk.CTkImage(light_image=img, dark_image=img, size=(44, 44))
            logo_lbl = ctk.CTkLabel(header, text="", image=self.logo_ctk_image)
            logo_lbl.pack(side="left", padx=(0, 14))
        except Exception:
            pass

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left", fill="both", expand=True)

        title_lbl = ctk.CTkLabel(
            title_box,
            text="Melody",
            font=("Segoe UI", 20, "bold"),
            text_color="#ffffff",
            anchor="w",
        )
        title_lbl.pack(fill="x")

        sub_lbl = ctk.CTkLabel(
            title_box,
            text="Autonomous AI Voice Copilot",
            font=("Segoe UI", 11),
            text_color="#a1a1aa",
            anchor="w",
        )
        sub_lbl.pack(fill="x")

        # 3. Host Computer OS & Build Badge Pill
        host_info = get_computer_build_info()
        build_pill = ctk.CTkFrame(
            card,
            corner_radius=14,
            fg_color="#27272a",
            border_width=1,
            border_color="#3f3f46",
        )
        build_pill.pack(fill="x", padx=16, pady=(0, 10))

        build_lbl = ctk.CTkLabel(
            build_pill,
            text=f"💻  {host_info}",
            font=("Consolas", 10, "bold"),
            text_color="#e4e4e7",
            anchor="center",
        )
        build_lbl.pack(fill="x", pady=5)

        # 4. Connection Status Pill
        self.status_frame = ctk.CTkFrame(
            card,
            corner_radius=16,
            fg_color="#1e293b",
            border_width=1,
            border_color="#334155",
        )
        self.status_frame.pack(pady=(0, 10))

        self.status_lbl = ctk.CTkLabel(
            self.status_frame,
            text="● Initializing secure bridge...",
            font=("Segoe UI", 11, "bold"),
            text_color="#38bdf8",
        )
        self.status_lbl.pack(padx=16, pady=4)

        # 5. Rounded QR Code Card
        self.qr_container = ctk.CTkFrame(
            card,
            corner_radius=22,
            fg_color="#09090b",
            border_width=1,
            border_color="#27272a",
        )
        self.qr_container.pack(pady=(0, 8), padx=20)

        self.qr_label = ctk.CTkLabel(
            self.qr_container,
            text="Generating QR Code...",
            font=("Segoe UI", 11),
            text_color="#71717a",
            width=220,
            height=220,
        )
        self.qr_label.pack(padx=12, pady=12)

        scan_hint = ctk.CTkLabel(
            card,
            text="Scan with your phone camera to connect",
            font=("Segoe UI", 11),
            text_color="#a1a1aa",
        )
        scan_hint.pack(pady=(0, 10))

        # 6. URL & One-Click Actions
        self.url_var = ctk.StringVar(value="Waiting for secure link...")
        self.url_entry = ctk.CTkEntry(
            card,
            textvariable=self.url_var,
            font=("Consolas", 11),
            corner_radius=10,
            fg_color="#09090b",
            border_width=1,
            border_color="#27272a",
            text_color="#38bdf8",
            height=36,
            state="readonly",
        )
        self.url_entry.pack(fill="x", padx=16, pady=(0, 8))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 12))

        self.copy_btn = ctk.CTkButton(
            btn_row,
            text="📋 Copy Link",
            font=("Segoe UI", 12, "bold"),
            corner_radius=10,
            fg_color="#0071e3",
            hover_color="#0077ed",
            text_color="#ffffff",
            height=38,
            command=self.copy_link,
        )
        self.copy_btn.pack(side="left", fill="x", expand=True, padx=(0, 5))

        self.open_btn = ctk.CTkButton(
            btn_row,
            text="🌐 Open on PC",
            font=("Segoe UI", 12),
            corner_radius=10,
            fg_color="#27272a",
            hover_color="#3f3f46",
            text_color="#f4f4f5",
            height=38,
            command=self.open_browser,
        )
        self.open_btn.pack(side="left", fill="x", expand=True, padx=(5, 0))

        # 7. Live Activity Bar
        activity_frame = ctk.CTkFrame(
            card,
            corner_radius=10,
            fg_color="#09090b",
            border_width=1,
            border_color="#27272a",
            height=34,
        )
        activity_frame.pack(fill="x", padx=16, pady=(0, 14), side="bottom")

        self.activity_lbl = ctk.CTkLabel(
            activity_frame,
            text="  Activity: Ready for commands from phone",
            font=("Segoe UI", 10),
            text_color="#71717a",
            anchor="w",
        )
        self.activity_lbl.pack(fill="x", pady=4, padx=8)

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
        self.status_frame.configure(fg_color="#064e3b", border_color="#14532d")
        self.status_lbl.configure(
            text="● Bridge Online (Ready to Control)",
            text_color="#4ade80",
        )
        self._render_qr(target_url)

    def _render_qr(self, url):
        try:
            import qrcode
            qr = qrcode.QRCode(box_size=6, border=1)
            qr.add_data(url)
            qr.make(fit=True)
            qr_img = qr.make_image(fill_color="#09090b", back_color="#ffffff").convert("RGBA")

            # Render onto an Apple squircle rounded white card with anti-aliased padding
            card_size = 210
            rounded_card = Image.new("RGBA", (card_size, card_size), (0, 0, 0, 0))
            draw = ImageDraw.Draw(rounded_card)
            draw.rounded_rectangle([(0, 0), (card_size - 1, card_size - 1)], radius=18, fill="#ffffff")

            inner_size = card_size - 24
            qr_resized = qr_img.resize((inner_size, inner_size), Image.Resampling.LANCZOS)
            offset = ((card_size - inner_size) // 2, (card_size - inner_size) // 2)
            rounded_card.paste(qr_resized, offset, qr_resized)

            self.qr_ctk_image = ctk.CTkImage(light_image=rounded_card, dark_image=rounded_card, size=(card_size, card_size))
            self.qr_label.configure(image=self.qr_ctk_image, text="")
        except Exception as e:
            self.qr_label.configure(text=f"QR Error: {e}")

    def copy_link(self):
        if self.current_url:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.current_url)
            self.copy_btn.configure(text="✓ Copied!", fg_color="#16a34a", hover_color="#15803d")
            self.root.after(2000, lambda: self.copy_btn.configure(text="📋 Copy Link", fg_color="#0071e3", hover_color="#0077ed"))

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
                            self.activity_lbl.configure(
                                text=f"  Last Command: {last_cmd[:45]}",
                                text_color="#38bdf8",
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


def launch_remote_gui():
    _enable_high_dpi()
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    root = ctk.CTk()
    _enable_dark_title_bar(root)
    app = MelodyRemoteApp(root)
    root.mainloop()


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
        try:
            import actions
            res = actions.parse_and_run(cmd)
            code = 0 if res else 1
        except Exception:
            code = 2
        os._exit(code)

    launch_remote_gui()


if __name__ == "__main__":
    main()

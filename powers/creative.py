"""Melody creative powers (gap-fill pack).

AUDIT (read before extending):
  Already covered elsewhere — DO NOT rebuild:
    - actions.do_draw + capabilities "draw" ......... MS Paint shape drawing
    - video_editor.py + actions.do_video_edit ...... timeline ops
      (cut/ripple/zoom/mark/jump/fullscreen/export/page/node/bypass/
       lumetri/balance/node_tree/shot_match/memories/revert/grade_full)
    - color_grade.py + actions.do_color_grade ...... 3D LUT generation/grading
    - win_ocr.py + actions.do_ocr_* ............... screen OCR / clicks
    - capabilities "ocr" / "gemini_vision" ........ vision QA / grounding
  Genuine gaps filled HERE (and only these):
    1. screen_record_start / screen_record_stop ... Xbox Game Bar (Win+Alt+R)
    2. gif_capture ............................... PIL timed region frames
    3. photo_resize / photo_convert / photo_watermark (PIL batch)
    4. video_trim / video_merge / video_convert / video_compress
       (ffmpeg when present, else Clipchamp/CapCut-open fallback — never faked)
    5. audio_extract (same ffmpeg condition)
  Explicitly OUT (registry-deferred, NOT implemented):
    - ai_background_removal ... needs ML model / extra deps (no new pip deps)
    - freeform_canvas_drag .... needs freeform pointer-path planner

Conventions:
  get_powers() -> list of {id, description, phrases, slots, run, verify?}
    phrases: {"en": [...], "hinglish": [...], "hindi": [...]} (trilingual)
    slots:   {name: {"question": str, "value": None}} (operators.fill_slots-able)
    run(params) -> (bool, msg); verify(params) -> bool (optional, best-effort)
  Heavy imports (pyautogui/PIL/actions) are lazy inside functions so the
  module imports cleanly and every OS touchpoint stays mockable in tests.
"""

import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------
# Deferred (explicitly OUT of scope) — documented, never implemented here.
# --------------------------------------------------------------------------

REGISTRY_DEFERRED = [
    {
        "id": "ai_background_removal",
        "reason": (
            "Deferred: needs an ML segmentation model plus new pip "
            "dependencies (no new deps allowed for this pack)."
        ),
    },
    {
        "id": "freeform_canvas_drag",
        "reason": (
            "Deferred: freeform pointer-path dragging needs a dedicated "
            "canvas planner (stroke paths, pressure, app-specific canvas "
            "geometry) — out of scope for hotkey/file-op powers."
        ),
    },
]

DEFERRED_IDS = tuple(d["id"] for d in REGISTRY_DEFERRED)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".gif"}

SCREEN_RECORD_HOTKEY = ("win", "alt", "r")

# --------------------------------------------------------------------------
# Small mockable OS seams (tests patch these — never call OS APIs directly
# from run() so every branch stays hermetic).
# --------------------------------------------------------------------------


def _hotkey(*keys: str) -> None:
    """Press a hotkey combo. Raises on failure so run() can report honestly."""
    import pyautogui

    pyautogui.hotkey(*keys)


def _grab_frame(bbox: Optional[tuple] = None):
    """Capture one screenshot frame (PIL Image)."""
    from PIL import ImageGrab

    return ImageGrab.grab(bbox=bbox)


def _has_ffmpeg() -> bool:
    """True when an ffmpeg binary is on PATH."""
    try:
        return shutil.which("ffmpeg") is not None
    except Exception:
        return False


def _ffmpeg_run(args: List[str], timeout: int = 180) -> str:
    """Run ffmpeg with args. Returns stdout tail; raises RuntimeError on failure."""
    cmd = ["ffmpeg", "-y"] + [str(a) for a in args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as e:
        raise RuntimeError("ffmpeg binary not found") from e
    if proc.returncode != 0:
        tail = ((proc.stderr or "")[-600:] or (proc.stdout or "")[-600:] or "unknown error").strip()
        raise RuntimeError(f"ffmpeg exited {proc.returncode}: {tail}")
    return (proc.stdout or "")[-300:]


def _open_fallback_editor() -> Tuple[bool, str]:
    """Open Clipchamp (then CapCut) for manual editing. Returns (ok, app)."""
    try:
        import actions  # lazy: keeps this module import-light
    except Exception:
        actions = None
    for app in ("Clipchamp", "CapCut"):
        try:
            if actions is not None:
                actions.do_open(app)
            else:
                os.startfile(app)  # type: ignore[attr-defined]
            return True, app
        except Exception:
            continue
    return False, ""


def _verify_file(path: str, min_bytes: int = 1) -> bool:
    try:
        return bool(path) and os.path.exists(path) and os.path.getsize(path) >= min_bytes
    except Exception:
        return False


def _captures_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Videos", "Captures")


def _recent_capture(within_secs: float = 180.0) -> Optional[str]:
    """Newest .mp4 in the Game Bar Captures folder if fresh, else None."""
    try:
        folder = _captures_dir()
        if not os.path.isdir(folder):
            return None
        now = time.time()
        best, best_mtime = None, 0.0
        for name in os.listdir(folder):
            if not name.lower().endswith(".mp4"):
                continue
            full = os.path.join(folder, name)
            try:
                mtime = os.path.getmtime(full)
            except Exception:
                continue
            if mtime > best_mtime:
                best, best_mtime = full, mtime
        if best and (now - best_mtime) <= within_secs:
            return best
        return None
    except Exception:
        return None


def _gamebar_widget_present() -> bool:
    """Best-effort check that an Xbox Game Bar capture widget is on screen."""
    try:
        import win32gui  # type: ignore

        hwnd = win32gui.GetForegroundWindow()
        title = (win32gui.GetWindowText(hwnd) or "").lower() if hwnd else ""
        return any(k in title for k in ("xbox game bar", "game bar", "capture"))
    except Exception:
        return False


def _verify_screen_record_active() -> bool:
    try:
        if _recent_capture():
            return True
    except Exception:
        pass
    try:
        return bool(_gamebar_widget_present())
    except Exception:
        return False


def _no_ffmpeg_result(op_label: str) -> Tuple[bool, str]:
    """Honest fallback: never claim the file op succeeded; open a real editor."""
    opened, app = _open_fallback_editor()
    where = f"Opened {app} so you can {op_label} manually." if opened else (
        "Could not open Clipchamp or CapCut either — install one of them."
    )
    return False, (
        f"ffmpeg is not installed, so I did not {op_label} automatically. "
        f"{where} (Install ffmpeg to enable one-step voice edits.)"
    )


# --------------------------------------------------------------------------
# Photo helpers (PIL only — allowed stack).
# --------------------------------------------------------------------------


def _collect_images(src: str) -> List[str]:
    src = os.path.expanduser((src or "").strip().strip("\"'"))
    if not src:
        return []
    if os.path.isfile(src):
        return [src] if os.path.splitext(src)[1].lower() in IMAGE_EXTS else []
    if os.path.isdir(src):
        out = []
        for name in sorted(os.listdir(src)):
            full = os.path.join(src, name)
            if os.path.isfile(full) and os.path.splitext(name)[1].lower() in IMAGE_EXTS:
                out.append(full)
        return out
    return []


def _resolve_dest(src_path: str, dest: str, suffix: str) -> str:
    dest = (dest or "").strip().strip("\"'")
    if dest:
        dest = os.path.expanduser(dest)
        if os.path.isdir(dest) or dest.endswith(("\\", "/")):
            os.makedirs(dest, exist_ok=True)
            return os.path.join(dest, os.path.basename(src_path))
        parent = os.path.dirname(os.path.abspath(dest))
        if parent:
            os.makedirs(parent, exist_ok=True)
        return dest
    root, ext = os.path.splitext(src_path)
    return f"{root}{suffix}{ext or '.png'}"


def _photo_batch(src: str, dest: str, suffix: str, worker: Callable[[str, str], None]) -> Tuple[bool, str]:
    files = _collect_images(src)
    if not files:
        return False, f"No photos found at {src!r}. Give me a photo file or a folder of photos."
    multi = len(files) > 1 or (dest and os.path.isdir(os.path.expanduser(dest)))
    done, failed = 0, []
    for f in files:
        try:
            out = _resolve_dest(f, dest, suffix) if multi or dest else _resolve_dest(f, "", suffix)
            worker(f, out)
            done += 1
        except Exception as e:
            failed.append(f"{os.path.basename(f)}: {e}")
    if done == 0:
        detail = (" " + "; ".join(failed[:2])) if failed else ""
        return False, f"Could not process any photos.{detail}"
    msg = f"Processed {done} photo(s)."
    if failed:
        msg += f" Skipped {len(failed)}: " + "; ".join(failed[:2])
    return True, msg


# --------------------------------------------------------------------------
# Power implementations: run(params) -> (bool, msg)
# --------------------------------------------------------------------------


def _run_screen_record_start(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        _hotkey(*SCREEN_RECORD_HOTKEY)
    except Exception as e:
        return False, f"Could not start screen recording: {e}"
    return True, (
        "Screen recording toggle sent via Xbox Game Bar (Win+Alt+R). "
        "Look for the capture widget; clips land in Videos\\Captures."
    )


def _run_screen_record_stop(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    try:
        _hotkey(*SCREEN_RECORD_HOTKEY)
    except Exception as e:
        return False, f"Could not stop screen recording: {e}"
    clip = None
    try:
        clip = _recent_capture(within_secs=300.0)
    except Exception:
        clip = None
    if clip:
        return True, f"Recording stopped. Newest clip: {clip}"
    return True, "Stop toggle sent via Xbox Game Bar. Your clip should be in Videos\\Captures."


def _run_gif_capture(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    try:
        duration = min(15.0, max(1.0, float(p.get("duration", 3.0))))
    except Exception:
        return False, "GIF duration must be a number of seconds (1-15)."
    try:
        fps = min(15, max(2, int(p.get("fps", 8))))
    except Exception:
        return False, "GIF fps must be a whole number (2-15)."
    output = os.path.expanduser(str(p.get("output", p.get("dest", "")) or "").strip().strip("\"'"))
    if not output:
        output = os.path.join(os.path.expanduser("~"), "Desktop", "melody_clip.gif")
    parent = os.path.dirname(os.path.abspath(output))
    try:
        os.makedirs(parent, exist_ok=True)
    except Exception as e:
        return False, f"Could not create output folder: {e}"
    bbox = p.get("bbox", p.get("region"))
    frames = []
    interval = 1.0 / fps
    deadline = time.monotonic() + duration
    try:
        while time.monotonic() < deadline and len(frames) < 200:
            frames.append(_grab_frame(bbox=bbox))
            time.sleep(interval)
    except Exception as e:
        return False, f"Screen capture failed, no GIF saved: {e}"
    if not frames:
        return False, "No frames captured, GIF not saved."
    try:
        frames[0].save(
            output, save_all=True, append_images=frames[1:],
            duration=int(1000 / fps), loop=0,
        )
    except Exception as e:
        return False, f"Could not save GIF to {output!r}: {e}"
    return True, f"Saved GIF ({len(frames)} frames, {duration:g}s) to {output}"


def _verify_gif_capture(params: Optional[Dict[str, Any]] = None) -> bool:
    p = params or {}
    output = os.path.expanduser(str(p.get("output", p.get("dest", "")) or "").strip())
    if not output:
        output = os.path.join(os.path.expanduser("~"), "Desktop", "melody_clip.gif")
    return _verify_file(output)


def _run_photo_resize(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = str(p.get("src", p.get("file", p.get("folder", ""))) or "")
    if not src.strip():
        return False, "Tell me which photo or folder to resize."
    try:
        width = int(p.get("width", 0) or 0)
        height = int(p.get("height", 0) or 0)
    except Exception:
        return False, "Width/height must be whole numbers (pixels)."
    if width <= 0 and height <= 0:
        width = 1280
    dest = str(p.get("dest", p.get("output", p.get("out_dir", ""))) or "")

    def worker(f: str, out: str) -> None:
        from PIL import Image

        with Image.open(f) as img:
            w, h = img.size
            if width > 0 and height > 0:
                target = (width, height)
            elif width > 0:
                target = (width, max(1, round(h * width / max(1, w))))
            else:
                target = (max(1, round(w * height / max(1, h))), height)
            resized = img.resize(target, Image.LANCZOS)
            resized.save(out)

    ok, msg = _photo_batch(src, dest, "_resized", worker)
    if ok:
        size_txt = f"{width}x{height}" if (width > 0 and height > 0) else (f"width {width}px" if width > 0 else f"height {height}px")
        return True, f"Resized to {size_txt}. {msg}"
    return False, msg


def _run_photo_convert(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = str(p.get("src", p.get("file", p.get("folder", ""))) or "")
    if not src.strip():
        return False, "Tell me which photo or folder to convert."
    fmt = str(p.get("format", p.get("to", "jpg")) or "jpg").strip().lower().lstrip(".")
    pil_fmt = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP", "bmp": "BMP"}.get(fmt)
    if not pil_fmt:
        return False, f"Unsupported format {fmt!r}. I convert to jpg, png, webp or bmp."
    dest = str(p.get("dest", p.get("output", p.get("out_dir", ""))) or "")

    def worker(f: str, out: str) -> None:
        from PIL import Image

        root, _ = os.path.splitext(out)
        final = f"{root}.{fmt if fmt != 'jpeg' else 'jpg'}"
        with Image.open(f) as img:
            if pil_fmt == "JPEG" and img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGB")
            img.save(final, pil_fmt)

    ok, msg = _photo_batch(src, dest, f"_converted", worker)
    if ok:
        return True, f"Converted to {fmt}. {msg}"
    return False, msg


def _run_photo_watermark(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = str(p.get("src", p.get("file", p.get("folder", ""))) or "")
    if not src.strip():
        return False, "Tell me which photo or folder to watermark."
    text = str(p.get("text", "") or "").strip() or "Melody"
    dest = str(p.get("dest", p.get("output", p.get("out_dir", ""))) or "")

    def worker(f: str, out: str) -> None:
        from PIL import Image, ImageDraw

        with Image.open(f).convert("RGBA") as base:
            overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            margin = max(10, base.size[0] // 40)
            try:
                from PIL import ImageFont

                font = ImageFont.load_default()
            except Exception:
                font = None
            bbox = draw.textbbox((0, 0), text, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            x, y = base.size[0] - tw - margin, base.size[1] - th - margin
            draw.text((x + 1, y + 1), text, font=font, fill=(0, 0, 0, 180))
            draw.text((x, y), text, font=font, fill=(255, 255, 255, 220))
            combined = Image.alpha_composite(base, overlay)
            if os.path.splitext(out)[1].lower() in (".jpg", ".jpeg"):
                combined.convert("RGB").save(out)
            else:
                combined.save(out)

    ok, msg = _photo_batch(src, dest, "_watermarked", worker)
    if ok:
        return True, f'Watermarked with "{text}". {msg}'
    return False, msg


def _default_video_dest(src: str, suffix: str, ext: Optional[str] = None) -> str:
    root, orig_ext = os.path.splitext(src)
    return f"{root}{suffix}{ext if ext is not None else orig_ext}"


def _run_video_trim(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = os.path.expanduser(str(p.get("src", p.get("file", "")) or "").strip().strip("\"'"))
    if not src or not os.path.isfile(src):
        return False, f"Video file not found: {src!r}. Tell me the exact file to trim."
    if not _has_ffmpeg():
        return _no_ffmpeg_result("trim this video")
    start = str(p.get("start", p.get("from_", p.get("from", "0"))) or "0").strip()
    duration = str(p.get("duration", p.get("length", p.get("for", "5"))) or "5").strip()
    dest = os.path.expanduser(str(p.get("dest", p.get("output", "")) or "").strip().strip("\"'"))
    if not dest:
        dest = _default_video_dest(src, "_trimmed")
    try:
        _ffmpeg_run(["-ss", start, "-i", src, "-t", duration, "-c", "copy", dest])
    except Exception as e:
        return False, f"Trim failed: {e}"
    if not _verify_file(dest):
        return False, f"ffmpeg ran but {dest!r} is missing. Trim not verified."
    return True, f"Trimmed video saved to {dest} (start {start}, length {duration}s)."


def _run_video_merge(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    raw = p.get("sources", p.get("files", p.get("src", "")))
    if isinstance(raw, (list, tuple)):
        sources = [os.path.expanduser(str(s).strip().strip("\"'")) for s in raw if str(s).strip()]
    else:
        sources = [os.path.expanduser(s.strip().strip("\"'")) for s in re.split(r"[;,\n]+", str(raw or "")) if s.strip()]
    missing = [s for s in sources if not os.path.isfile(s)]
    if len(sources) < 2:
        return False, "Merging needs at least two video files. Tell me the files to join."
    if missing:
        return False, f"These files were not found: {', '.join(missing[:3])}."
    if not _has_ffmpeg():
        return _no_ffmpeg_result("merge these videos")
    dest = os.path.expanduser(str(p.get("dest", p.get("output", "")) or "").strip().strip("\"'"))
    if not dest:
        first_dir = os.path.dirname(os.path.abspath(sources[0])) or os.path.expanduser("~")
        dest = os.path.join(first_dir, "melody_merged.mp4")
    listfile = None
    try:
        fd, listfile = tempfile.mkstemp(suffix=".txt", prefix="melody_concat_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for s in sources:
                f.write("file '" + s.replace("'", "'\\''") + "'\n")
        _ffmpeg_run(["-f", "concat", "-safe", "0", "-i", listfile, "-c", "copy", dest])
    except Exception as e:
        return False, f"Merge failed: {e}"
    finally:
        try:
            if listfile and os.path.exists(listfile):
                os.remove(listfile)
        except Exception:
            pass
    if not _verify_file(dest):
        return False, f"ffmpeg ran but {dest!r} is missing. Merge not verified."
    return True, f"Merged {len(sources)} videos into {dest}."


def _run_video_convert(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = os.path.expanduser(str(p.get("src", p.get("file", "")) or "").strip().strip("\"'"))
    if not src or not os.path.isfile(src):
        return False, f"Video file not found: {src!r}. Tell me the exact file to convert."
    if not _has_ffmpeg():
        return _no_ffmpeg_result("convert this video")
    dest = os.path.expanduser(str(p.get("dest", p.get("output", p.get("to", ""))) or "").strip().strip("\"'"))
    fmt = str(p.get("format", "") or "").strip().lower().lstrip(".")
    if dest and fmt and not dest.lower().endswith(f".{fmt}"):
        dest = f"{dest}.{fmt}"
    if not dest:
        dest = _default_video_dest(src, "_converted", f".{fmt}" if fmt else None)
    try:
        _ffmpeg_run(["-i", src, dest])
    except Exception as e:
        return False, f"Convert failed: {e}"
    if not _verify_file(dest):
        return False, f"ffmpeg ran but {dest!r} is missing. Convert not verified."
    return True, f"Converted video saved to {dest}."


def _run_video_compress(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = os.path.expanduser(str(p.get("src", p.get("file", "")) or "").strip().strip("\"'"))
    if not src or not os.path.isfile(src):
        return False, f"Video file not found: {src!r}. Tell me the exact file to compress."
    if not _has_ffmpeg():
        return _no_ffmpeg_result("compress this video")
    try:
        crf = str(int(p.get("crf", 28)))
    except Exception:
        return False, "Compression quality (crf) must be a whole number, e.g. 28."
    dest = os.path.expanduser(str(p.get("dest", p.get("output", "")) or "").strip().strip("\"'"))
    if not dest:
        dest = _default_video_dest(src, "_compressed")
    try:
        _ffmpeg_run(["-i", src, "-vcodec", "libx264", "-crf", crf,
                     "-preset", "veryfast", "-acodec", "aac", dest])
    except Exception as e:
        return False, f"Compress failed: {e}"
    if not _verify_file(dest):
        return False, f"ffmpeg ran but {dest!r} is missing. Compress not verified."
    return True, f"Compressed video saved to {dest}."


def _run_audio_extract(params: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    p = params or {}
    src = os.path.expanduser(str(p.get("src", p.get("file", p.get("video", "")) or "").strip().strip("\"'")))
    if not src or not os.path.isfile(src):
        return False, f"Video file not found: {src!r}. Tell me which video to pull audio from."
    if not _has_ffmpeg():
        return _no_ffmpeg_result("pull the audio out of this video")
    dest = os.path.expanduser(str(p.get("dest", p.get("output", "")) or "").strip().strip("\"'"))
    if not dest:
        dest = _default_video_dest(src, "_audio", ".mp3")
    try:
        _ffmpeg_run(["-i", src, "-vn", "-acodec", "libmp3lame", dest])
    except Exception as e:
        return False, f"Audio extraction failed: {e}"
    if not _verify_file(dest):
        return False, f"ffmpeg ran but {dest!r} is missing. Extraction not verified."
    return True, f"Audio track saved to {dest}."


# --------------------------------------------------------------------------
# Registry: get_powers()
# --------------------------------------------------------------------------


def _slot(question: str) -> Dict[str, Any]:
    return {"question": question, "value": None}


def get_powers() -> List[Dict[str, Any]]:
    """Return the creative gap-fill powers.

    Each power: {id, description, phrases{en,hinglish,hindi}, slots, run, verify?}
    Deferred items (AI background removal, freeform canvas drag) are listed
    in REGISTRY_DEFERRED and intentionally absent here.
    """
    return [
        {
            "id": "screen_record_start",
            "description": "Start screen recording via Xbox Game Bar (Win+Alt+R).",
            "phrases": {
                "en": [
                    "start screen recording",
                    "record my screen",
                    "start recording the screen",
                    "screen record now",
                ],
                "hinglish": [
                    "screen recording shuru karo",
                    "screen record karo",
                    "screen recording start karo",
                ],
                "hindi": [
                    "स्क्रीन रिकॉर्डिंग शुरू करो",
                    "स्क्रीन रिकॉर्ड करो",
                ],
            },
            "slots": {},
            "run": _run_screen_record_start,
            "verify": lambda params=None: _verify_screen_record_active(),
        },
        {
            "id": "screen_record_stop",
            "description": "Stop screen recording via Xbox Game Bar (Win+Alt+R).",
            "phrases": {
                "en": [
                    "stop screen recording",
                    "stop recording the screen",
                    "finish screen recording",
                ],
                "hinglish": [
                    "screen recording band karo",
                    "screen recording roko",
                    "recording stop karo",
                ],
                "hindi": [
                    "स्क्रीन रिकॉर्डिंग बंद करो",
                    "स्क्रीन रिकॉर्डिंग रोको",
                ],
            },
            "slots": {},
            "run": _run_screen_record_stop,
            "verify": None,
        },
        {
            "id": "gif_capture",
            "description": "Capture a short GIF of the screen region with PIL frames.",
            "phrases": {
                "en": [
                    "capture a gif",
                    "record a gif of the screen",
                    "make a gif",
                    "screen to gif",
                ],
                "hinglish": [
                    "gif banao",
                    "screen ka gif capture karo",
                    "gif record karo",
                ],
                "hindi": [
                    "गिफ बनाओ",
                    "स्क्रीन का गिफ बनाओ",
                ],
            },
            "slots": {
                "duration": _slot("How many seconds should the GIF be?"),
                "fps": _slot("How many frames per second?"),
                "output": _slot("Where should I save the GIF?"),
            },
            "run": _run_gif_capture,
            "verify": _verify_gif_capture,
        },
        {
            "id": "photo_resize",
            "description": "Batch-resize photos with PIL.",
            "phrases": {
                "en": [
                    "resize my photos",
                    "resize this photo",
                    "make photos smaller",
                    "batch resize pictures",
                ],
                "hinglish": [
                    "photo resize karo",
                    "photos chhoti karo",
                    "picture resize karo",
                ],
                "hindi": [
                    "फोटो रीसाइज करो",
                    "तस्वीर छोटी करो",
                ],
            },
            "slots": {
                "src": _slot("Which photo or folder should I resize?"),
                "width": _slot("What width in pixels? (blank keeps aspect)"),
                "height": _slot("What height in pixels? (blank keeps aspect)"),
                "dest": _slot("Where should I save the resized photos?"),
            },
            "run": _run_photo_resize,
            "verify": None,
        },
        {
            "id": "photo_convert",
            "description": "Batch-convert photos to jpg/png/webp/bmp with PIL.",
            "phrases": {
                "en": [
                    "convert photo to png",
                    "convert my photos to jpg",
                    "change photo format",
                    "convert picture format",
                ],
                "hinglish": [
                    "photo convert karo",
                    "photo ko png me badlo",
                    "photos jpg me convert karo",
                ],
                "hindi": [
                    "फोटो कन्वर्ट करो",
                    "तस्वीर का फॉर्मेट बदलो",
                ],
            },
            "slots": {
                "src": _slot("Which photo or folder should I convert?"),
                "format": _slot("Convert to which format? (jpg, png, webp, bmp)"),
                "dest": _slot("Where should I save the converted photos?"),
            },
            "run": _run_photo_convert,
            "verify": None,
        },
        {
            "id": "photo_watermark",
            "description": "Stamp a text watermark on photos with PIL.",
            "phrases": {
                "en": [
                    "watermark my photos",
                    "add watermark to photo",
                    "stamp text on picture",
                ],
                "hinglish": [
                    "photo par watermark lagao",
                    "photos me watermark add karo",
                    "picture par naam likho",
                ],
                "hindi": [
                    "फोटो पर वॉटरमार्क लगाओ",
                    "तस्वीर पर नाम लिखो",
                ],
            },
            "slots": {
                "src": _slot("Which photo or folder should I watermark?"),
                "text": _slot("What text should the watermark say?"),
                "dest": _slot("Where should I save the watermarked photos?"),
            },
            "run": _run_photo_watermark,
            "verify": None,
        },
        {
            "id": "video_trim",
            "description": "Trim/cut a video file segment with ffmpeg (fallback: open editor).",
            "phrases": {
                "en": [
                    "trim this video",
                    "cut this video",
                    "cut a clip from video",
                    "trim video segment",
                ],
                "hinglish": [
                    "video trim karo",
                    "video cut karo",
                    "video ka clip kaato",
                ],
                "hindi": [
                    "वीडियो ट्रिम करो",
                    "वीडियो काटो",
                ],
            },
            "slots": {
                "src": _slot("Which video file should I trim?"),
                "start": _slot("Start at what time? (seconds or hh:mm:ss)"),
                "duration": _slot("How long should the clip be? (seconds)"),
                "dest": _slot("Where should I save the trimmed video?"),
            },
            "run": _run_video_trim,
            "verify": None,
        },
        {
            "id": "video_merge",
            "description": "Join/merge video files with ffmpeg concat (fallback: open editor).",
            "phrases": {
                "en": [
                    "merge these videos",
                    "join videos together",
                    "combine video files",
                ],
                "hinglish": [
                    "videos merge karo",
                    "videos ko jodo",
                    "video files combine karo",
                ],
                "hindi": [
                    "वीडियो मर्ज करो",
                    "वीडियो जोड़ो",
                ],
            },
            "slots": {
                "sources": _slot("Which video files should I join?"),
                "dest": _slot("Where should I save the merged video?"),
            },
            "run": _run_video_merge,
            "verify": None,
        },
        {
            "id": "video_convert",
            "description": "Convert a video file to another container with ffmpeg (fallback: open editor).",
            "phrases": {
                "en": [
                    "convert this video to mp4",
                    "convert video format",
                    "change video to mkv",
                ],
                "hinglish": [
                    "video convert karo",
                    "video ko mp4 me badlo",
                    "video format change karo",
                ],
                "hindi": [
                    "वीडियो कन्वर्ट करो",
                    "वीडियो का फॉर्मेट बदलो",
                ],
            },
            "slots": {
                "src": _slot("Which video file should I convert?"),
                "dest": _slot("What should the converted file be called?"),
                "format": _slot("Convert to which container? (mp4, mkv, mov, webm)"),
            },
            "run": _run_video_convert,
            "verify": None,
        },
        {
            "id": "video_compress",
            "description": "Compress/shrink a video file with ffmpeg (fallback: open editor).",
            "phrases": {
                "en": [
                    "compress this video",
                    "shrink video size",
                    "make video smaller",
                ],
                "hinglish": [
                    "video compress karo",
                    "video ka size kam karo",
                    "video chhota karo",
                ],
                "hindi": [
                    "वीडियो कंप्रेस करो",
                    "वीडियो का साइज कम करो",
                ],
            },
            "slots": {
                "src": _slot("Which video file should I compress?"),
                "dest": _slot("Where should I save the compressed video?"),
                "crf": _slot("What quality? (crf 18 best … 35 smallest, default 28)"),
            },
            "run": _run_video_compress,
            "verify": None,
        },
        {
            "id": "audio_extract",
            "description": "Extract the audio track from a video with ffmpeg (fallback: open editor).",
            "phrases": {
                "en": [
                    "extract audio from video",
                    "pull audio out of video",
                    "video se audio nikalo",
                    "save audio track",
                ],
                "hinglish": [
                    "video se audio nikalo",
                    "audio extract karo",
                    "video ka audio save karo",
                ],
                "hindi": [
                    "वीडियो से ऑडियो निकालो",
                    "ऑडियो एक्सट्रैक्ट करो",
                ],
            },
            "slots": {
                "src": _slot("Which video should I pull audio from?"),
                "dest": _slot("Where should I save the audio file?"),
            },
            "run": _run_audio_extract,
            "verify": None,
        },
    ]


# --------------------------------------------------------------------------
# Phrase matching (trilingual, word-order tolerant for natural voice input).
# --------------------------------------------------------------------------


def _words(text: str) -> List[str]:
    return [w for w in re.split(r"\s+", (text or "").strip().lower()) if w]


def _phrase_score(phrase: str, text_words: List[str]) -> int:
    """Tokens of phrase must all appear in order in text; score = token count."""
    ptoks = _words(phrase)
    if not ptoks:
        return 0
    i = 0
    for w in text_words:
        if w == ptoks[i]:
            i += 1
            if i == len(ptoks):
                return len(ptoks)
    return 0


def match_power(text: str) -> Optional[Dict[str, Any]]:
    """Best-matching power for a voice transcript, or None."""
    text_words = _words(text)
    if not text_words:
        return None
    best, best_score = None, 0
    for power in get_powers():
        for lang_phrases in (power.get("phrases") or {}).values():
            for phrase in lang_phrases or []:
                score = _phrase_score(phrase, text_words)
                if score > best_score:
                    best, best_score = power, score
    return best


def match_power_id(text: str) -> Optional[str]:
    """Power id for a voice transcript, or None."""
    power = match_power(text)
    return power["id"] if power else None

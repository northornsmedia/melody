"""Melody Office powers — voice-driven files, dictation, clipboard, and text tools.

Trilingual voice entry-point for everyday office work. Each power is a dict::

    {"id": str,
     "phrases": {"en": [regex...], "hi_roman": [...], "hi_deva": [...]},
     "slots": {name: {"question": str, "required": bool}},
     "run": fn(params) -> (bool, msg),
     "verify": fn(params) -> bool}            # optional

Ownership: this file is owned by the Office team. It must NEVER import from
or duplicate other teams' live behaviour — it only *calls* existing
primitives (actions.do_open/do_type/do_clipboard/do_file_*, brain gateway,
speaker.say) via lazy imports so unit tests stay hermetic.

Gap notes (checked before writing, per brief):
- Excel COM automation already lives in actions.do_excel — NOT duplicated
  here. office.calc covers only local math + offline currency/unit convert.
- actions.do_open/do_type/do_clipboard/do_file_read/do_file_write already
  exist — this module only wires voice phrases/slots/verification around
  them and fills the gaps (move/copy/rename/delete/find/zip/read-aloud,
  dictate formatting, clipboard history, expanders, rewrite, calc).
- PDF/DOCX parsing uses stdlib only (zipfile + xml for DOCX, best-effort
  stream-text scan for PDF). Limits are reported honestly in messages.
- Rewrite routes through brain's existing gateway chat ONLY when
  brain.is_configured(); otherwise local simple transforms. No-op offline.
- No new pip dependencies: stdlib only (+ existing stack via lazy imports).
"""

import ast
import io
import json
import math
import operator as _operator
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _clean(value):
    """Strip quotes/whitespace and expand user/vars. Never raises."""
    try:
        s = str(value if value is not None else "").strip()
    except Exception:
        return ""
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        s = s[1:-1].strip()
    try:
        s = os.path.expandvars(os.path.expanduser(s))
    except Exception:
        pass
    return s


def _default_base():
    try:
        return os.path.join(os.path.expanduser("~"), "Desktop")
    except Exception:
        return os.getcwd()


def _resolve(path, base=None):
    """Resolve a voice-given path. Absolute paths pass through untouched
    (tests use temp dirs); relative names resolve under Desktop like
    actions.do_file_write."""
    s = _clean(path)
    if not s:
        return ""
    if os.path.isabs(s):
        return os.path.normpath(s)
    root = _clean(base) or _default_base()
    return os.path.normpath(os.path.join(root, s))


def _protected(path):
    """True for paths we must never delete (drive roots, home dir)."""
    try:
        p = os.path.normpath(path)
        home = os.path.normpath(os.path.expanduser("~"))
        if p == home:
            return True
        drive, _ = os.path.splitdrive(p)
        if p in (drive + os.sep, drive, os.sep):
            return True
        if len(p) <= 3:
            return True
    except Exception:
        return True
    return False


def _truthy(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "y", "haan", "हाँ")


# ---------------------------------------------------------------------------
# file ops (open / move / copy / rename / delete / new)
# ---------------------------------------------------------------------------


def _run_file_open(params):
    target = _resolve((params or {}).get("target"))
    if not target:
        return False, "Which file or folder should I open?"
    if os.path.exists(target):
        try:
            opener = getattr(os, "startfile", None)
            if opener is not None:
                opener(target)
            else:  # non-Windows fallback
                subprocess.run(["xdg-open", target], capture_output=True, timeout=10)
            return True, "Opened %s." % os.path.basename(target)
        except Exception as e:
            return False, "Could not open %s: %s." % (target, e)
    # Fall back to the existing app/file opener for known apps & web targets.
    try:
        import actions
        if actions.do_open(str((params or {}).get("target") or "")):
            return True, "Opened %s." % target
    except Exception as e:
        return False, "Could not open %s: %s." % (target, e)
    return False, "File not found: %s." % target


def _verify_file_open(params):
    target = _resolve((params or {}).get("target"))
    if not target:
        return False
    if os.path.exists(target):
        return True
    # Non-file targets (apps/URLs) are handled by actions.do_open; the run
    # result already reports success, so verify only guards empty input.
    return bool(str((params or {}).get("target") or "").strip())


def _run_file_move(params):
    params = params or {}
    src = _resolve(params.get("src"))
    dest = _resolve(params.get("dest"))
    if not src or not dest:
        return False, "Tell me the source and destination."
    if not os.path.exists(src):
        return False, "Source not found: %s." % src
    try:
        if os.path.isdir(dest):
            dest = os.path.join(dest, os.path.basename(src))
        parent = os.path.dirname(os.path.abspath(dest))
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.move(src, dest)
        return True, "Moved to %s." % dest
    except Exception as e:
        return False, "Move failed: %s." % e


def _verify_file_move(params):
    params = params or {}
    dest = _resolve(params.get("dest"))
    if not dest:
        return False
    if os.path.isdir(dest):
        dest = os.path.join(dest, os.path.basename(_resolve(params.get("src"))))
    return os.path.exists(dest) and not os.path.exists(_resolve(params.get("src")))


def _run_file_copy(params):
    params = params or {}
    src = _resolve(params.get("src"))
    dest = _resolve(params.get("dest"))
    if not src or not dest:
        return False, "Tell me the source and destination."
    if not os.path.exists(src):
        return False, "Source not found: %s." % src
    try:
        if os.path.isdir(dest):
            dest = os.path.join(dest, os.path.basename(src))
        parent = os.path.dirname(os.path.abspath(dest))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dest)
        return True, "Copied to %s." % dest
    except Exception as e:
        return False, "Copy failed: %s." % e


def _verify_file_copy(params):
    params = params or {}
    dest = _resolve(params.get("dest"))
    if not dest:
        return False
    if os.path.isdir(dest):
        dest = os.path.join(dest, os.path.basename(_resolve(params.get("src"))))
    return os.path.exists(dest)


def _run_file_rename(params):
    params = params or {}
    src = _resolve(params.get("src"))
    new_name = _clean(params.get("new_name"))
    if not src or not new_name:
        return False, "Tell me the file and the new name."
    if not os.path.exists(src):
        return False, "File not found: %s." % src
    try:
        if os.path.isabs(new_name) or os.sep in new_name or "/" in new_name:
            dest = _resolve(new_name)
        else:
            dest = os.path.join(os.path.dirname(os.path.abspath(src)), new_name)
        os.rename(src, dest)
        return True, "Renamed to %s." % os.path.basename(dest)
    except Exception as e:
        return False, "Rename failed: %s." % e


def _verify_file_rename(params):
    params = params or {}
    src = _resolve(params.get("src"))
    new_name = _clean(params.get("new_name"))
    if not src or not new_name:
        return False
    if os.path.isabs(new_name) or os.sep in new_name or "/" in new_name:
        dest = _resolve(new_name)
    else:
        dest = os.path.join(os.path.dirname(os.path.abspath(src)), new_name)
    return os.path.exists(dest)


def _run_file_delete(params):
    target = _resolve((params or {}).get("target"))
    if not target:
        return False, "Which file or folder should I delete?"
    if not os.path.exists(target):
        return False, "File not found: %s." % target
    if _protected(target):
        return False, "Refusing to delete a system location: %s." % target
    try:
        if os.path.isfile(target) or os.path.islink(target):
            os.remove(target)
        elif os.path.isdir(target):
            shutil.rmtree(target)
        else:
            os.remove(target)
        return True, "Deleted %s." % os.path.basename(target)
    except Exception as e:
        return False, "Delete failed: %s." % e


def _verify_file_delete(params):
    target = _resolve((params or {}).get("target"))
    return bool(target) and not os.path.exists(target)


def _run_file_new(params):
    params = params or {}
    name = _clean(params.get("name"))
    if not name:
        return False, "What should the new file or folder be called?"
    kind = str(params.get("kind") or "file").strip().lower()
    if kind in ("dir", "directory"):
        kind = "folder"
    if kind not in ("file", "folder"):
        kind = "file"
    # Voice may include the kind word ("new folder Photos"); strip it.
    name = re.sub(r"^(?:file|folder|dir)\s+", "", name, flags=re.IGNORECASE).strip()
    if not name:
        return False, "What should the new file or folder be called?"
    path = _resolve(name)
    try:
        if kind == "folder":
            os.makedirs(path, exist_ok=False)
            return True, "Created folder %s." % path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if os.path.exists(path):
            return False, "Already exists: %s." % path
        content = params.get("content")
        with open(path, "w", encoding="utf-8") as f:
            f.write("" if content is None else str(content))
        return True, "Created file %s." % path
    except FileExistsError:
        return False, "Already exists: %s." % path
    except Exception as e:
        return False, "Create failed: %s." % e


def _verify_file_new(params):
    params = params or {}
    name = re.sub(r"^(?:file|folder|dir)\s+", "", _clean(params.get("name")),
                  flags=re.IGNORECASE).strip()
    if not name:
        return False
    return os.path.exists(_resolve(name))


# ---------------------------------------------------------------------------
# find files by name / recency
# ---------------------------------------------------------------------------

_FIND_SCAN_CAP = 5000
_FIND_RESULT_CAP = 20


def _run_file_find(params):
    params = params or {}
    query = str(params.get("query") or "").strip()
    recent = _truthy(params.get("recent"))
    if query.lower() in ("latest", "recent", "newest", "last", "taza", "ताज़ा", "ताजा"):
        recent = True
        query = ""
    if not query and not recent:
        return False, "Tell me a file name, or say latest."
    directory = _resolve(params.get("directory")) if params.get("directory") \
        else _default_base()
    if not os.path.isdir(directory):
        return False, "Folder not found: %s." % directory
    hits = []
    scanned = 0
    q = query.lower()
    try:
        for root, _dirs, files in os.walk(directory):
            for fn in files:
                scanned += 1
                if scanned > _FIND_SCAN_CAP:
                    break
                if q and q not in fn.lower():
                    continue
                fp = os.path.join(root, fn)
                try:
                    mt = os.path.getmtime(fp)
                except OSError:
                    continue
                hits.append((mt, fp))
            if scanned > _FIND_SCAN_CAP:
                break
    except Exception as e:
        return False, "Search failed: %s." % e
    if not hits:
        return False, "No files matching %r in %s." % (query, directory)
    hits.sort(key=lambda h: h[0], reverse=True)
    hits = hits[:_FIND_RESULT_CAP]
    lines = [fp for _mt, fp in hits]
    if recent and not query:
        return True, "Latest files:\n" + "\n".join(lines)
    return True, "Found %d file(s):\n%s" % (len(lines), "\n".join(lines))


def _verify_file_find(params):
    params = params or {}
    directory = _resolve(params.get("directory")) if params.get("directory") \
        else _default_base()
    return os.path.isdir(directory)


# ---------------------------------------------------------------------------
# zip / unzip (stdlib zipfile + PowerShell fallback)
# ---------------------------------------------------------------------------


def _zip_norm_op(op):
    op = str(op or "zip").strip().lower()
    if op in ("compress", "archive", "zip it", "zip"):
        return "zip"
    if op in ("extract", "expand", "unzip it", "unzip"):
        return "unzip"
    return op


def _zip_default_dest(op, src, dest):
    dest = _clean(dest)
    if dest:
        return _resolve(dest)
    if op == "zip":
        if os.path.isfile(src):
            return src + ".zip"
        return src.rstrip(os.sep) + ".zip"
    base = src
    if base.lower().endswith(".zip"):
        base = base[:-4]
    return base + "_unzipped"


def _powershell_archive(op, src, dest):
    """PowerShell Compress-Archive / Expand-Archive fallback. Mocked in tests."""
    if op == "zip":
        cmd = 'Compress-Archive -Path "%s" -DestinationPath "%s" -Force' % (src, dest)
    else:
        cmd = 'Expand-Archive -Path "%s" -DestinationPath "%s" -Force' % (src, dest)
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                   capture_output=True, text=True, timeout=60)


def _run_file_zip(params):
    params = params or {}
    op = _zip_norm_op(params.get("op"))
    if op not in ("zip", "unzip"):
        return False, "Say zip or unzip."
    src = _resolve(params.get("source"))
    if not src:
        return False, "Which file or folder?"
    dest = _zip_default_dest(op, src, params.get("dest"))
    if not os.path.exists(src):
        return False, "Source not found: %s." % src
    if op == "zip":
        try:
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
                if os.path.isfile(src):
                    zf.write(src, os.path.basename(src))
                else:
                    for root, _dirs, files in os.walk(src):
                        for fn in files:
                            fp = os.path.join(root, fn)
                            zf.write(fp, os.path.relpath(fp, os.path.dirname(src)))
            return True, "Zipped to %s." % dest
        except Exception as first_e:
            try:
                _powershell_archive("zip", src, dest)
            except Exception as e2:
                return False, "Zip failed: %s / %s." % (first_e, e2)
            if os.path.exists(dest):
                return True, "Zipped to %s (PowerShell fallback)." % dest
            return False, "Zip failed: %s." % first_e
    else:
        if not zipfile.is_zipfile(src):
            # Not a zip archive: try PowerShell anyway, else report honestly.
            try:
                _powershell_archive("unzip", src, dest)
            except Exception as e:
                return False, "Not a zip archive: %s (%s)." % (src, e)
            if os.path.exists(dest):
                return True, "Extracted to %s (PowerShell fallback)." % dest
            return False, "Not a zip archive: %s." % src
        try:
            os.makedirs(dest, exist_ok=True)
            with zipfile.ZipFile(src, "r") as zf:
                zf.extractall(dest)
            return True, "Extracted to %s." % dest
        except Exception as first_e:
            try:
                _powershell_archive("unzip", src, dest)
            except Exception as e2:
                return False, "Unzip failed: %s / %s." % (first_e, e2)
            if os.path.exists(dest):
                return True, "Extracted to %s (PowerShell fallback)." % dest
            return False, "Unzip failed: %s." % first_e


def _verify_file_zip(params):
    params = params or {}
    op = _zip_norm_op(params.get("op"))
    src = _resolve(params.get("source"))
    if not src:
        return False
    dest = _zip_default_dest(op, src, params.get("dest"))
    try:
        return os.path.exists(dest) and os.path.getsize(dest) > 0 if op == "zip" \
            else os.path.exists(dest)
    except OSError:
        return False


# ---------------------------------------------------------------------------
# read-aloud (TXT / DOCX / PDF — stdlib only, honest limits)
# ---------------------------------------------------------------------------

_READ_LIMIT_CHARS = 20000
_SPEAK_LIMIT_CHARS = 2000
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _read_txt_file(path):
    with io.open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _read_docx_file(path):
    """DOCX text via stdlib zipfile + ElementTree (word/document.xml).

    Text paragraphs only — images, tables layout, headers/footers,
    footnotes, and tracked-change metadata are not preserved.
    """
    with zipfile.ZipFile(path, "r") as zf:
        try:
            xml_bytes = zf.read("word/document.xml")
        except KeyError:
            raise ValueError("not a Word document (word/document.xml missing)")
    root = ET.fromstring(xml_bytes)
    paras = []
    for p in root.iter(_W_NS + "p"):
        runs = [n.text for n in p.iter(_W_NS + "t") if n.text]
        paras.append("".join(runs))
    text = "\n".join(paras).strip()
    # Drop empty docx shell text.
    return text


def _read_pdf_best_effort(path):
    """Best-effort PDF text scan with stdlib only.

    Extracts literal strings drawn with Tj/TJ operators. Works for simple
    text PDFs; does NOT handle compressed object streams, embedded fonts
    with custom encodings, scanned/image PDFs, or complex layouts.
    """
    with io.open(path, "rb") as f:
        raw = f.read(10 * 1024 * 1024)  # 10 MB cap
    if not raw.startswith(b"%PDF"):
        raise ValueError("not a PDF file")
    latin = raw.decode("latin-1", errors="ignore")
    # Literal "(...)" strings immediately used as text-showing operands.
    chunks = re.findall(r"\((?:\\.|[^\\()])*\)\s*(?:Tj|TJ|')", latin)
    out = []
    for c in chunks:
        body = c[:c.rfind(")")][1:]
        body = body.replace("\\\\", "\x00").replace("\\)", ")").replace("\\(", "(")
        body = body.replace("\x00", "\\")
        body = body.replace("\\n", " ").replace("\\r", " ")
        body = re.sub(r"\\[0-7]{1,3}", " ", body)
        body = body.strip()
        if body:
            out.append(body)
    return " ".join(out).strip()


def _run_read_aloud(params):
    path = _resolve((params or {}).get("path"))
    if not path:
        return False, "Which file should I read aloud?"
    if not os.path.isfile(path):
        return False, "File not found: %s." % path
    ext = os.path.splitext(path)[1].lower()
    note = ""
    try:
        if ext == ".txt" or ext == "":
            text = _read_txt_file(path)
        elif ext == ".docx":
            text = _read_docx_file(path)
            note = " DOCX text only (formatting, images, and tables layout skipped)."
        elif ext == ".pdf":
            text = _read_pdf_best_effort(path)
            note = (" Best-effort built-in PDF extraction only (no PDF library"
                    " installed; scanned/image PDFs and complex layouts unsupported).")
        else:
            # Honest attempt: many files (.md, .csv, .log, .json) are plain text.
            try:
                text = _read_txt_file(path)
                note = " Read as plain text; formatting not preserved."
            except Exception:
                return False, ("Cannot read %s files with built-in tools only"
                               " (no new libraries allowed)." % (ext or "this"))
    except Exception as e:
        return False, "Could not read %s: %s." % (os.path.basename(path), e)
    text = (text or "").strip()
    if "\x00" in text:
        return False, ("Looks like a binary file (%s); built-in text reading"
                       " covers TXT/DOCX/PDF text only." % os.path.basename(path))
    if not text:
        if ext == ".pdf":
            return False, ("No text extracted from this PDF with built-in tools only"
                           " (scanned/image PDFs unsupported; install a PDF library"
                           " for full support).")
        return False, "No readable text in %s." % os.path.basename(path)
    if len(text) > _READ_LIMIT_CHARS:
        text = text[:_READ_LIMIT_CHARS]
        note += " Truncated to %d chars." % _READ_LIMIT_CHARS
    spoken = text if len(text) <= _SPEAK_LIMIT_CHARS else text[:_SPEAK_LIMIT_CHARS]
    try:
        import speaker
        speaker.say(spoken)
    except Exception:
        pass
    return True, "Read %s (%d chars).%s" % (os.path.basename(path), len(text), note)


def _verify_read_aloud(params):
    path = _resolve((params or {}).get("path"))
    if not path or not os.path.isfile(path):
        return False
    return os.path.splitext(path)[1].lower() in ("", ".txt", ".docx", ".pdf",
                                                 ".md", ".csv", ".log", ".json")


# ---------------------------------------------------------------------------
# dictate with formatting ("new paragraph", "bold that", "heading")
# ---------------------------------------------------------------------------

_DICTATE_SUBS = [
    # (pattern, replacement) — applied in order, case-insensitive.
    (r"\bnew\s+paragraph\b", "\n\n"),
    (r"\bnaya\s+paragraph\b", "\n\n"),
    ("नया पैराग्राफ", "\n\n"),
    ("नया पैरागraf", "\n\n"),
    (r"\bnew\s+line\b", "\n"),
    (r"\bnay[ai]\s+line\b", "\n"),
    ("नई लाइन", "\n"),
    ("नई पंक्ति", "\n"),
    (r"\bfull\s+stop\b", "."),
    (r"\bcomma\b", ","),
    (r"\bquestion\s+mark\b", "?"),
    ("पूर्ण विराम", "."),
]


def _apply_dictation_format(text):
    """Apply voice formatting commands. Returns formatted text."""
    out = str(text or "")
    for pat, repl in _DICTATE_SUBS:
        try:
            out = re.sub(pat, repl, out, flags=re.IGNORECASE)
        except re.error:
            if isinstance(pat, str):
                out = out.replace(pat, repl)
    # "heading <words>" (EN) / "heading: <words>" -> uppercase title block.
    def _heading_en(m):
        return "\n" + m.group(1).strip().upper() + "\n"

    out = re.sub(r"\bheading\s*:?\s+(.+?)(?=\n|$)", _heading_en, out,
                 flags=re.IGNORECASE)
    out = re.sub(r"\bशीर्षक\s*:?\s+(.+?)(?=\n|$)",
                 lambda m: "\n" + m.group(1).strip() + "\n", out)
    # "bold that" / "ise bold karo" / "इसे बोल्ड करो" -> wrap previous
    # paragraph in **markers** (plain-text bold for editors/chat).
    bold_marks = (r"\bbold\s+that\b", r"\bise\s+bold\s+karo\b", "इसे बोल्ड करो",
                  "इसे बोल्ड करो")
    needs_bold = False
    for pat in bold_marks:
        try:
            new_out, n = re.subn(pat, "", out, flags=re.IGNORECASE)
        except re.error:
            new_out, n = (out.replace(pat, ""), 1) if pat in out else (out, 0)
        if n:
            out = new_out
            needs_bold = True
    if needs_bold:
        parts = [p for p in re.split(r"\n\s*\n", out) if p.strip()]
        if parts:
            parts[-1] = "**" + parts[-1].strip() + "**"
            out = "\n\n".join(parts)
    # Collapse 3+ newlines and strip; keep intentional paragraph breaks.
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out


def _run_dictate(params):
    text = str((params or {}).get("text") or "")
    if not text.strip():
        return False, "What should I write?"
    formatted = _apply_dictation_format(text)
    if not formatted:
        return False, "Nothing to write after formatting."
    try:
        import actions
        actions.do_type(formatted)
    except Exception as e:
        return False, "Dictation failed: %s." % e
    return True, "Dictated %d chars with formatting." % len(formatted)


# ---------------------------------------------------------------------------
# clipboard manager: history + pin + paste-N
# ---------------------------------------------------------------------------

_CLIP_HISTORY = []
_CLIP_PINNED = []
_CLIP_MAX = 50


def push_clip(text):
    """Record text at the front of clipboard history. Returns entry or None."""
    s = str(text or "")
    if not s.strip():
        return None
    if s in _CLIP_HISTORY:
        _CLIP_HISTORY.remove(s)
    _CLIP_HISTORY.insert(0, s)
    del _CLIP_HISTORY[_CLIP_MAX:]
    return s


def clip_history(limit=10):
    try:
        n = max(1, int(limit))
    except (TypeError, ValueError):
        n = 10
    return list(_CLIP_HISTORY[:n])


def pin_clip(entry):
    s = str(entry or "")
    if not s.strip():
        return False
    if s not in _CLIP_PINNED:
        _CLIP_PINNED.append(s)
    push_clip(s)
    return True


def _clip_index(params):
    raw = str((params or {}).get("index") or "").strip()
    if not raw:
        text = str((params or {}).get("text") or "")
        m = re.search(r"\b(\d{1,2})\b", text)
        if m:
            raw = m.group(1)
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 1
    return max(1, n)


def _run_clipboard(params):
    params = params or {}
    op = str(params.get("op") or "history").strip().lower()
    if op in ("show", "list", "get", "history", "recent"):
        op = "history"
    if op in ("copy", "add", "save", "remember", "push"):
        op = "push"
    if op in ("paste it", "paste it now"):
        op = "paste"
    if op == "history":
        items = clip_history(10)
        if not items:
            try:
                import pyperclip
                current = pyperclip.paste()
            except Exception:
                current = ""
            if current and str(current).strip():
                push_clip(str(current))
                items = clip_history(10)
        if not items:
            return False, "Clipboard history is empty."
        lines = ["%d. %s" % (i + 1, s[:80]) for i, s in enumerate(items)]
        pinned = " Pinned: %s." % "; ".join(s[:40] for s in _CLIP_PINNED) \
            if _CLIP_PINNED else ""
        return True, "Clipboard history:\n" + "\n".join(lines) + pinned
    if op == "push":
        text = str(params.get("text") or "").strip()
        if not text:
            try:
                import pyperclip
                text = str(pyperclip.paste() or "").strip()
            except Exception:
                text = ""
        if not text:
            return False, "What should I remember?"
        push_clip(text)
        try:
            import actions
            actions.do_clipboard("copy", text)
        except Exception:
            pass
        return True, "Saved to clipboard history (%d kept)." % len(_CLIP_HISTORY)
    if op == "pin":
        idx = _clip_index(params)
        text = str(params.get("text") or "").strip()
        if not text:
            items = clip_history(_CLIP_MAX)
            if 1 <= idx <= len(items):
                text = items[idx - 1]
        if not text:
            return False, "Which clipboard entry should I pin?"
        pin_clip(text)
        return True, "Pinned: %s." % text[:80]
    if op == "paste":
        idx = _clip_index(params)
        items = clip_history(_CLIP_MAX)
        if not items:
            return False, "Clipboard history is empty."
        if not 1 <= idx <= len(items):
            return False, "Only %d entries kept; say paste 1-%d." % (len(items), len(items))
        entry = items[idx - 1]
        try:
            import actions
            actions.do_clipboard("copy", entry)
            actions.do_clipboard("paste")
        except Exception as e:
            return False, "Paste failed: %s." % e
        return True, "Pasted entry %d: %s." % (idx, entry[:80])
    return False, "Say history, remember, pin, or paste with a number."


def _verify_clipboard(params):
    params = params or {}
    op = str(params.get("op") or "history").strip().lower()
    if op in ("paste", "pin"):
        idx = _clip_index(params)
        if op == "pin" and str(params.get("text") or "").strip():
            return True
        return 1 <= idx <= len(_CLIP_HISTORY)
    return True


# ---------------------------------------------------------------------------
# text expanders (local gitignored config map)
# ---------------------------------------------------------------------------

_DEFAULT_EXPANDERS = {
    "my-address": "Flat 4B, Sunshine Apartments, MG Road, Bengaluru 560001",
    "my-email": "me@example.com",
    "my-phone": "+91-98765-43210",
    "thanks-note": "Thanks for your message. I will get back to you shortly.",
    "my-signature": "Best regards,\nMelody User",
}


def _expander_path():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    return os.path.join(root, "scratch", "melody_expanders.json")


def load_expanders():
    """Defaults merged with scratch/melody_expanders.json (gitignored dir)."""
    merged = dict(_DEFAULT_EXPANDERS)
    try:
        with io.open(_expander_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k, v in data.items():
                merged[_norm_expander_key(k)] = str(v)
    except Exception:
        pass
    return merged


def _norm_expander_key(key):
    s = re.sub(r"[\s_]+", "-", str(key or "").strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    if s.startswith("my-") or s in _DEFAULT_EXPANDERS or "-" in s:
        return s
    # "my address" spoken without "my" still maps when unambiguous.
    if not s.startswith("my-") and ("my-" + s) in _DEFAULT_EXPANDERS:
        return "my-" + s
    return s


def _run_expand(params):
    key = _norm_expander_key((params or {}).get("key"))
    if not key:
        return False, "Which shortcut should I expand?"
    table = load_expanders()
    if key not in table:
        return False, ("Unknown shortcut %r. Known: %s."
                       % (key, ", ".join(sorted(table))))
    value = table[key]
    try:
        import actions
        actions.do_type(value)
    except Exception as e:
        return False, "Expansion failed: %s." % e
    return True, "Expanded %s (%d chars)." % (key, len(value))


def _verify_expand(params):
    key = _norm_expander_key((params or {}).get("key"))
    return bool(key) and key in load_expanders()


# ---------------------------------------------------------------------------
# rewrite selection: formal / casual / shorter
# ---------------------------------------------------------------------------

_REWRITE_STYLES = ("formal", "casual", "shorter")

_CONTRACTIONS = [
    (r"\byou are\b", "you're"), (r"\bit is\b", "it's"),
    (r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"),
    (r"\bcannot\b", "can't"), (r"\bI am\b", "I'm"),
    (r"\bwe are\b", "we're"), (r"\bthey are\b", "they're"),
    (r"\bwill not\b", "won't"), (r"\bhave not\b", "haven't"),
    (r"\bhas not\b", "hasn't"), (r"\bcould not\b", "couldn't"),
    (r"\bwould not\b", "wouldn't"), (r"\bshould not\b", "shouldn't"),
]

_FORMAL_FIXES = [
    (r"\bwanna\b", "want to"), (r"\bgonna\b", "going to"),
    (r"\bgotta\b", "have got to"), (r"\bya\b", "you"),
    (r"\bthx\b", "thanks"), (r"\bpls\b", "please"),
    (r"\bu\b", "you"), (r"\bur\b", "your"),
]


def _local_rewrite(text, style):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if style == "formal":
        for pat, repl in _FORMAL_FIXES:
            t = re.sub(pat, repl, t, flags=re.IGNORECASE)

        def _cap(m):
            return m.group(1) + m.group(2).upper()

        t = re.sub(r"(^|[.!?]\s+)([a-z])", _cap, t)
        if t and t[-1] not in ".!?":
            t += "."
        return t
    if style == "casual":
        for pat, repl in _CONTRACTIONS:
            t = re.sub(pat, repl, t, flags=re.IGNORECASE)
        return t
    # shorter: first sentence, else first 12 words.
    m = re.search(r"^.+?[.!?](?=\s|$)", t)
    if m:
        return m.group(0).strip()
    words = t.split()
    if len(words) > 12:
        return " ".join(words[:12]) + "…"
    return t


def _brain_rewrite(text, style):
    """Route through the existing brain gateway when configured.

    Returns rewritten text, or None when offline/unconfigured/failed so the
    caller falls back to local transforms (graceful no-op offline).
    """
    try:
        import brain
    except Exception:
        return None
    try:
        if not brain.is_configured():
            return None
        key, model = brain.get_conf()
        if not key:
            return None
        prompt = ("Rewrite the text below in a %s style. Reply with ONLY the "
                  "rewritten text, no quotes or commentary:\n\n%s" % (style, text))
        body = {"model": model, "temperature": 0.2, "max_tokens": 512,
                "messages": [{"role": "user", "content": prompt}]}
        data = brain._post_gateway_chat(body, key, timeout=20)
        content = ((data or {}).get("choices", [{}])[0]
                   .get("message", {}).get("content", "") or "").strip()
        return content or None
    except Exception:
        return None


def _norm_rewrite_style(style):
    s = str(style or "formal").strip().lower()
    if s in ("formal", "official", "polished", "professional"):
        return "formal"
    if s in ("casual", "informal", "friendly", "relaxed"):
        return "casual"
    if s in ("shorter", "short", "concise", "brief", "summarize"):
        return "shorter"
    return "formal"


def _run_rewrite(params):
    params = params or {}
    text = str(params.get("text") or "")
    if not text.strip():
        try:
            import pyperclip
            text = str(pyperclip.paste() or "")
        except Exception:
            text = ""
    if not text.strip():
        return False, "Select some text first, or tell me the text."
    style = _norm_rewrite_style(params.get("style"))
    rewritten = _brain_rewrite(text.strip(), style)
    offline = rewritten is None
    if rewritten is None:
        rewritten = _local_rewrite(text.strip(), style)
    if not rewritten:
        return False, "Could not rewrite that text."
    try:
        import actions
        actions.do_clipboard("copy", rewritten)
    except Exception:
        pass
    tail = " (offline simple transform)" if offline else " (AI rewrite)"
    shown = rewritten if len(rewritten) <= 160 else rewritten[:160] + "…"
    return True, "Rewrote (%s)%s: %s" % (style, tail, shown)


def _verify_rewrite(params):
    params = params or {}
    text = str(params.get("text") or "").strip()
    if text:
        return True
    try:
        import pyperclip
        return bool(str(pyperclip.paste() or "").strip())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# calculate + currency/unit convert (local math, offline rates)
# ---------------------------------------------------------------------------

_BINOPS = {ast.Add: _operator.add, ast.Sub: _operator.sub,
           ast.Mult: _operator.mul, ast.Div: _operator.truediv,
           ast.Mod: _operator.mod, ast.Pow: _operator.pow,
           ast.FloorDiv: _operator.floordiv}
_UNARYOPS = {ast.UAdd: _operator.pos, ast.USub: _operator.neg}
_MATH_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round,
               "sin": math.sin, "cos": math.cos, "tan": math.tan,
               "log": math.log, "exp": math.exp, "floor": math.floor,
               "ceil": math.ceil}

_CURRENCY_RATES = {  # units per 1 USD — OFFLINE APPROXIMATIONS, not live.
    "USD": 1.0, "INR": 83.5, "EUR": 0.92, "GBP": 0.79, "JPY": 149.6,
    "AED": 3.67, "CAD": 1.36, "AUD": 1.52, "CNY": 7.24, "CHF": 0.90,
}
_CURRENCY_ALIASES = {
    "dollar": "USD", "dollars": "USD", "usd": "USD", "$": "USD",
    "डॉलर": "USD", "डालर": "USD",
    "rupee": "INR", "rupees": "INR", "rupaye": "INR", "rupay": "INR",
    "inr": "INR", "₹": "INR", "रुपये": "INR", "रुपए": "INR",
    "euro": "EUR", "euros": "EUR", "eur": "EUR", "यूरो": "EUR",
    "pound": "GBP", "pounds": "GBP", "gbp": "GBP",
    "yen": "JPY", "jpy": "JPY", "yuan": "CNY", "cny": "CNY",
    "dirham": "AED", "aed": "AED", "franc": "CHF", "chf": "CHF",
}

_UNIT_TO_BASE = {
    "km": ("length", 1000.0), "m": ("length", 1.0),
    "cm": ("length", 0.01), "mm": ("length", 0.001),
    "mi": ("length", 1609.344), "mile": ("length", 1609.344),
    "miles": ("length", 1609.344), "ft": ("length", 0.3048),
    "feet": ("length", 0.3048), "foot": ("length", 0.3048),
    "in": ("length", 0.0254), "inch": ("length", 0.0254),
    "inches": ("length", 0.0254), "yd": ("length", 0.9144),
    "yard": ("length", 0.9144),
    "kg": ("weight", 1.0), "g": ("weight", 0.001),
    "gram": ("weight", 0.001), "grams": ("weight", 0.001),
    "lb": ("weight", 0.45359237), "lbs": ("weight", 0.45359237),
    "pound_w": ("weight", 0.45359237),
    "oz": ("weight", 0.028349523125), "t": ("weight", 1000.0),
    "ton": ("weight", 1000.0),
    "l": ("volume", 1.0), "liter": ("volume", 1.0),
    "litre": ("volume", 1.0), "ml": ("volume", 0.001),
    "gal": ("volume", 3.785411784), "gallon": ("volume", 3.785411784),
    "qt": ("volume", 0.946352946),
}
_TEMP_UNITS = ("c", "celsius", "f", "fahrenheit", "k", "kelvin")


def _norm_currency(token):
    return _CURRENCY_ALIASES.get(str(token or "").strip().lower())


def _safe_eval(expr):
    """Evaluate arithmetic with ast. Returns (True, number) or (False, err)."""
    s = str(expr or "").strip()
    if not s:
        return False, "empty expression"
    s = re.sub(r"[=?.!]+$", "", s).strip()
    s = s.replace("^", "**").replace("×", "*").replace("÷", "/")
    s = re.sub(r"\bplus\b", "+", s)
    s = re.sub(r"\bminus\b", "-", s)
    s = re.sub(r"\b(multiply|times|guna)\b", "*", s)
    s = re.sub(r"\b(divided\s+by|divide|bhag)\b", "/", s)
    if re.search(r"[a-df-zA-DF-Z_\"'\\;@#$&|~`]", s):
        # Letters survive only inside whitelisted math function names.
        names = set(re.findall(r"[A-Za-z_]+", s)) - set(_MATH_FUNCS)
        if names:
            return False, "unsupported: %s" % sorted(names)[0]
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as e:
        return False, "bad expression (%s)" % e

    def _ev(node):
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                raise ValueError("not arithmetic")
            if isinstance(node.value, (int, float)):
                return node.value
            raise ValueError("not a number")
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            return _BINOPS[type(node.op)](_ev(node.left), _ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARYOPS:
            return _UNARYOPS[type(node.op)](_ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in _MATH_FUNCS and not node.keywords:
            return _MATH_FUNCS[node.func.id](*[_ev(a) for a in node.args])
        raise ValueError("unsupported expression")

    try:
        val = _ev(tree)
    except ZeroDivisionError:
        return False, "division by zero"
    except Exception as e:
        return False, str(e)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False, "not arithmetic"
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return False, "undefined result"
    return True, val


def _convert_currency(amount, src, dst):
    rates = _CURRENCY_RATES
    usd = amount / rates[src]
    return usd * rates[dst]


def _convert_units(amount, src, dst):
    s = str(src or "").strip().lower()
    d = str(dst or "").strip().lower()
    if s in _TEMP_UNITS and d in _TEMP_UNITS:
        return _convert_temp(amount, s[0], d[0])
    if s not in _UNIT_TO_BASE or d not in _UNIT_TO_BASE:
        return None
    cat_s, f_s = _UNIT_TO_BASE[s]
    cat_d, f_d = _UNIT_TO_BASE[d]
    if cat_s != cat_d:
        return None
    return amount * f_s / f_d


def _convert_temp(amount, s, d):
    if s == d:
        return amount
    c = amount
    if s == "f":
        c = (amount - 32.0) * 5.0 / 9.0
    elif s == "k":
        c = amount - 273.15
    if d == "c":
        return c
    if d == "f":
        return c * 9.0 / 5.0 + 32.0
    return c + 273.15


def _fmt_num(val):
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    if isinstance(val, float):
        return "%.4g" % val
    return str(val)


def _run_calc(params):
    params = params or {}
    amount = params.get("amount")
    src_u = str(params.get("from_unit") or "").strip()
    dst_u = str(params.get("to_unit") or "").strip()
    if amount not in (None, "") and src_u and dst_u:
        try:
            qty = float(str(amount).strip())
        except (TypeError, ValueError):
            return False, "Bad amount: %r." % amount
        src_c = _norm_currency(src_u)
        dst_c = _norm_currency(dst_u)
        if src_c and dst_c:
            val = _convert_currency(qty, src_c, dst_c)
            return True, "%s %s = %s %s. (Offline approximate rates, not live.)" % (
                _fmt_num(qty), src_c, _fmt_num(val), dst_c)
        val = _convert_units(qty, src_u, dst_u)
        if val is None:
            return False, "Cannot convert %s to %s." % (src_u, dst_u)
        return True, "%s %s = %s %s." % (_fmt_num(qty), src_u, _fmt_num(val), dst_u)
    expr = str(params.get("expression") or "").strip()
    if not expr:
        return False, "What should I calculate?"
    ok, val = _safe_eval(expr)
    if not ok:
        return False, "Cannot calculate %r (%s)." % (expr, val)
    return True, "%s = %s." % (expr, _fmt_num(val))


def _verify_calc(params):
    params = params or {}
    if str(params.get("expression") or "").strip():
        ok, _val = _safe_eval(params.get("expression"))
        return ok
    if params.get("amount") not in (None, "") and params.get("from_unit") \
            and params.get("to_unit"):
        return True
    return False


# ---------------------------------------------------------------------------
# power registry (14 powers)
# ---------------------------------------------------------------------------

_POWERS = [
    {
        "id": "office.file_open",
        "phrases": {
            "en": [
                r"\bopen\s+(?:the\s+)?file\s+(?P<target>.+)",
                r"\bopen\s+(?:the\s+)?folder\s+(?P<target>.+)",
                r"\bopen\s+(?P<target>.+\.(?:pdf|docx?|txt|xlsx?|png|jpe?g|mp3|mp4|zip))",
            ],
            "hi_roman": [
                r"\b(?P<target>.+?)\s+file\s+khol\w*",
                r"\bkhol\w*\s+(?P<target>.+?)\s*file",
                r"\bfolder\s+khol\w*\s+(?P<target>.+)",
            ],
            "hi_deva": [
                r"\b(?P<target>.+?)\s+फाइल\s+खोल[\wऀ-ॿ]*",
                r"\bखोल[\wऀ-ॿ]*\s+(?P<target>.+)",
                r"\bफोल्डर\s+खोल[\wऀ-ॿ]*\s*(?P<target>.+)",
            ],
        },
        "slots": {
            "target": {"question": "Which file or folder should I open?",
                       "required": True},
        },
        "run": _run_file_open,
        "verify": _verify_file_open,
    },
    {
        "id": "office.file_move",
        "phrases": {
            "en": [
                r"\bmove\s+(?:file\s+|folder\s+)?(?P<src>.+?)\s+to\s+(?P<dest>.+)",
                r"\bshift\s+(?:file\s+|folder\s+)?(?P<src>.+?)\s+to\s+(?P<dest>.+)",
            ],
            "hi_roman": [
                r"\b(?P<src>.+?)\s+(?:file\s+|folder\s+)?ko\s+(?P<dest>.+?)\s*(?:me|mein|men)\s+bhej\w*",
                r"\bmove\s+kar\w*\s+(?P<src>.+?)\s+ko\s+(?P<dest>.+)",
            ],
            "hi_deva": [
                r"\b(?P<src>.+?)\s+(?:फाइल\s+|फ़ाइल\s+|फोल्डर\s+)?को\s+(?P<dest>.+?)\s*में\s+भेज[\wऀ-ॿ]*",
                r"\bमूव\s+कर[\wऀ-ॿ]*\s+(?P<src>.+?)\s+को\s+(?P<dest>.+)",
            ],
        },
        "slots": {
            "src": {"question": "Which file should I move?", "required": True},
            "dest": {"question": "Where should I move it?", "required": True},
        },
        "run": _run_file_move,
        "verify": _verify_file_move,
    },
    {
        "id": "office.file_copy",
        "phrases": {
            "en": [
                r"\bcopy\s+(?:file\s+|folder\s+)?(?P<src>.+?)\s+to\s+(?P<dest>.+)",
                r"\bduplicate\s+(?:file\s+|folder\s+)?(?P<src>.+?)\s+to\s+(?P<dest>.+)",
            ],
            "hi_roman": [
                r"\b(?P<src>.+?)\s+(?:file\s+|folder\s+)?ki\s+copy\s+(?P<dest>.+?)\s*(?:me|mein|men)\s+bana\w*",
                r"\bcopy\s+kar\w*\s+(?P<src>.+?)\s+ko\s+(?P<dest>.+)",
            ],
            "hi_deva": [
                r"\b(?P<src>.+?)\s+(?:फाइल\s+|फ़ाइल\s+)?की\s+कॉपी\s+(?P<dest>.+?)\s*में\s+बना[\wऀ-ॿ]*",
                r"\bकॉपी\s+कर[\wऀ-ॿ]*\s+(?P<src>.+?)\s+को\s+(?P<dest>.+)",
            ],
        },
        "slots": {
            "src": {"question": "Which file should I copy?", "required": True},
            "dest": {"question": "Where should I copy it?", "required": True},
        },
        "run": _run_file_copy,
        "verify": _verify_file_copy,
    },
    {
        "id": "office.file_rename",
        "phrases": {
            "en": [
                r"\brename\s+(?:file\s+|folder\s+)?(?P<src>.+?)\s+to\s+(?P<new_name>.+)",
            ],
            "hi_roman": [
                r"\b(?P<src>.+?)\s+ka\s+naam\s+badal\s+kar\s+(?P<new_name>.+)\s+kar\s+do",
                r"\brename\s+kar\w*\s+(?P<src>.+?)\s+ko\s+(?P<new_name>.+)",
            ],
            "hi_deva": [
                r"\b(?P<src>.+?)\s+का\s+नाम\s+बदल\s*कर\s+(?P<new_name>.+)\s+कर\s+दो",
                r"\bरीनेम\s+कर[\wऀ-ॿ]*\s+(?P<src>.+?)\s+को\s+(?P<new_name>.+)",
            ],
        },
        "slots": {
            "src": {"question": "Which file should I rename?", "required": True},
            "new_name": {"question": "What should the new name be?", "required": True},
        },
        "run": _run_file_rename,
        "verify": _verify_file_rename,
    },
    {
        "id": "office.file_delete",
        "phrases": {
            "en": [
                r"\bdelete\s+(?:the\s+)?(?:file\s+|folder\s+)?(?P<target>.+)",
                r"\bremove\s+(?:the\s+)?(?:file\s+|folder\s+)?(?P<target>.+)",
            ],
            "hi_roman": [
                r"\b(?P<target>.+?)\s+(?:file\s+|folder\s+)?(?:hatao|mitao|delete\s+kar\w*)",
                r"\bdelete\s+kar\w*\s+(?P<target>.+)",
            ],
            "hi_deva": [
                r"\b(?P<target>.+?)\s+(?:फाइल\s+|फ़ाइल\s+|फोल्डर\s+)?(?:हटाओ|मिटाओ)",
                r"\bडिलीट\s+कर[\wऀ-ॿ]*\s+(?P<target>.+)",
            ],
        },
        "slots": {
            "target": {"question": "Which file or folder should I delete?",
                       "required": True},
        },
        "run": _run_file_delete,
        "verify": _verify_file_delete,
    },
    {
        "id": "office.file_new",
        "phrases": {
            "en": [
                r"\bcreate\s+(?:a\s+|an\s+|the\s+)?new\s+(?P<kind>file|folder)\s+(?P<name>.+)",
                r"\bmake\s+(?:a\s+|an\s+)?new\s+(?P<kind>file|folder)\s+(?P<name>.+)",
                r"\bnew\s+(?P<kind>file|folder)\s+bana\w*\s+(?P<name>.+)",
            ],
            "hi_roman": [
                r"\bnay[ai]\s+(?P<kind>file|folder)\s+bana\w*\s*(?P<name>.*)",
                r"\b(?P<kind>file|folder)\s+bana\w*\s+(?P<name>.+)",
            ],
            "hi_deva": [
                r"\bनय[ाी]\s+(?P<kind>फाइल|फ़ाइल|फोल्डर)\s+बना[\wऀ-ॿ]*\s*(?P<name>.*)",
                r"\b(?P<kind>फाइल|फ़ाइल|फोल्डर)\s+बना[\wऀ-ॿ]*\s+(?P<name>.+)",
            ],
        },
        "slots": {
            "name": {"question": "What should the new file or folder be called?",
                     "required": True},
            "kind": {"question": "File or folder?", "required": False},
            "content": {"question": "What should the file contain?",
                        "required": False},
        },
        "run": _run_file_new,
        "verify": _verify_file_new,
    },
    {
        "id": "office.file_find",
        "phrases": {
            "en": [
                r"\bfind\s+(?:the\s+)?file\s+(?P<query>.+)",
                r"\bsearch\s+(?:for\s+)?(?:file\s+)?(?P<query>.+)",
                r"\bshow\s+(?:me\s+)?(?:the\s+)?latest\s+files\b",
                r"\brecent\s+files\b",
            ],
            "hi_roman": [
                r"\b(?P<query>.+?)\s+file\s+dhund\w*",
                r"\bfile\s+dhund\w*\s+(?P<query>.+)",
                r"\blatest\s+files?\s+dhund\w*",
                r"\bhal\s+ki\s+files?\s+dikhao\b",
            ],
            "hi_deva": [
                r"\b(?P<query>.+?)\s+फाइल\s+ढूंढ[\wऀ-ॿ]*",
                r"\bफाइल\s+ढूंढ[\wऀ-ॿ]*\s+(?P<query>.+)",
                r"\bताज़ा\s+फाइलें\s+दिखाओ",
                r"\bहाल\s+की\s+फाइलें\s+दिखाओ",
            ],
        },
        "slots": {
            "query": {"question": "Which file name should I search for?",
                      "required": False},
            "directory": {"question": "Which folder should I search in?",
                          "required": False},
            "recent": {"question": "Sort by most recent?", "required": False},
        },
        "run": _run_file_find,
        "verify": _verify_file_find,
    },
    {
        "id": "office.file_zip",
        "phrases": {
            "en": [
                r"\bzip\s+(?:the\s+)?(?:file\s+|folder\s+)?(?P<source>.+)",
                r"\bunzip\s+(?P<source>.+)",
                r"\bextract\s+(?P<source>.+)",
                r"\bcompress\s+(?P<source>.+)",
            ],
            "hi_roman": [
                r"\b(?P<source>.+?)\s+ko\s+zip\s+kar\w*",
                r"\bzip\s+kar\w*\s+(?P<source>.+)",
                r"\bunzip\s+kar\w*\s+(?P<source>.+)",
            ],
            "hi_deva": [
                r"\b(?P<source>.+?)\s+को\s+ज़िप\s+कर[\wऀ-ॿ]*",
                r"\bज़िप\s+कर[\wऀ-ॿ]*\s+(?P<source>.+)",
                r"\bफोल्डर\s+ज़िप\s+कर[\wऀ-ॿ]*",
                r"\bअनज़िप\s+कर[\wऀ-ॿ]*\s+(?P<source>.+)",
            ],
        },
        "slots": {
            "source": {"question": "Which file or folder?", "required": True},
            "op": {"question": "Zip or unzip?", "required": False},
            "dest": {"question": "Where should the result go?", "required": False},
        },
        "run": _run_file_zip,
        "verify": _verify_file_zip,
    },
    {
        "id": "office.read_aloud",
        "phrases": {
            "en": [
                r"\bread\s+(?:the\s+)?file\s+(?P<path>.+?)\s+aloud",
                r"\bread\s+aloud\s+(?P<path>.+)",
                r"\bread\s+(?:the\s+)?(?:file\s+)?(?P<path>.+\.(?:pdf|docx?|txt|md))",
            ],
            "hi_roman": [
                r"\b(?P<path>.+?)\s+padh\s+kar\s+sunao",
                r"\bpadho\s+(?P<path>.+)",
                r"\bsunao\s+(?P<path>.+)",
            ],
            "hi_deva": [
                r"\b(?P<path>.+?)\s+पढ़\s*कर\s+सुनाओ",
                r"\bपढ़ो\s+(?P<path>.+)",
                r"\bसुनाओ\s+(?P<path>.+)",
            ],
        },
        "slots": {
            "path": {"question": "Which file should I read aloud?",
                     "required": True},
        },
        "run": _run_read_aloud,
        "verify": _verify_read_aloud,
    },
    {
        "id": "office.dictate",
        "phrases": {
            "en": [
                r"\bdictate\s+(?P<text>.+)",
                r"\btype\s+with\s+formatting\s+(?P<text>.+)",
                r"\bwrite\s+with\s+formatting\s+(?P<text>.+)",
            ],
            "hi_roman": [
                r"\blikho\s+(?P<text>.+)",
            ],
            "hi_deva": [
                r"\bलिखो\s+(?P<text>.+)",
            ],
        },
        "slots": {
            "text": {"question": "What should I write?", "required": True},
        },
        "run": _run_dictate,
    },
    {
        "id": "office.clipboard",
        "phrases": {
            "en": [
                r"\bclipboard\s+history\b",
                r"\bshow\s+(?:me\s+)?(?:my\s+)?clipboard\b",
                r"\bpaste\s+(?:clip\s+|entry\s+)?(?P<index>\d+)",
                r"\bpin\s+(?:clip\s+|entry\s+)?(?P<index>\d+)",
                r"\bremember\s+(?:this\s+)?(?P<text>.+)",
            ],
            "hi_roman": [
                r"\bclipboard\s+(?:itihas|history)\s+dikhao",
                r"\bpaste\s+kar\w*\s+(?:clip\s+)?(?P<index>\d+)",
                r"\byaad\s+rakho\s+(?P<text>.+)",
            ],
            "hi_deva": [
                r"\bक्लिपबोर्ड\s+इतिहास\s+दिखाओ",
                r"\bपेस्ट\s+कर[\wऀ-ॿ]*\s+(?P<index>\d+)",
                r"\bयाद\s+रखो\s+(?P<text>.+)",
            ],
        },
        "slots": {
            "op": {"question": "History, remember, pin, or paste?",
                   "required": False},
            "index": {"question": "Which entry number?", "required": False},
            "text": {"question": "Which text?", "required": False},
        },
        "run": _run_clipboard,
        "verify": _verify_clipboard,
    },
    {
        "id": "office.expand",
        "phrases": {
            "en": [
                r"\bexpand\s+(?P<key>[\w][\w\- ]*)",
                r"\btype\s+my\s+(?P<key>address|email|phone|signature)",
                r"\binsert\s+(?P<key>my\-[\w\-]+)",
            ],
            "hi_roman": [
                r"\bmera\s+(?P<key>address|email|phone|pata)\s+likho",
                r"\bexpand\s+kar\w*\s+(?P<key>[\w][\w\- ]*)",
            ],
            "hi_deva": [
                r"\bमेरा\s+(?P<key>पता|ईमेल|फोन)\s+लिखो",
            ],
        },
        "slots": {
            "key": {"question": "Which shortcut should I expand?",
                    "required": True},
        },
        "run": _run_expand,
        "verify": _verify_expand,
    },
    {
        "id": "office.rewrite",
        "phrases": {
            "en": [
                r"\brewrite\s+(?:this\s+|that\s+|selection\s+)?(?P<style>formal|casual|shorter)\b\s*(?P<text>.*)",
                r"\bmake\s+(?:this|it|that)\s+(?P<style>formal|casual|shorter)\b\s*(?P<text>.*)",
            ],
            "hi_roman": [
                r"\bise\s+(?P<style>formal|casual|short)\s+mein\s+(?:likho|badlo|kar\s+do)\b\s*(?P<text>.*)",
                r"\brewrite\s+kar\w*\s+(?P<style>formal|casual|short)\b\s*(?P<text>.*)",
            ],
            "hi_deva": [
                r"\bइसे\s+(?P<style>औपचारिक|अनौपचारिक|छोटा)\s+में\s+(?:लिखो|बदलो)\s*(?P<text>.*)",
            ],
        },
        "slots": {
            "text": {"question": "Which text should I rewrite?",
                     "required": True},
            "style": {"question": "Formal, casual, or shorter?",
                      "required": False},
        },
        "run": _run_rewrite,
        "verify": _verify_rewrite,
    },
    {
        "id": "office.calc",
        "phrases": {
            "en": [
                r"\bcalculate\s+(?P<expression>.+)",
                r"\bwhat\s+is\s+(?P<expression>[\d\s+\-*/().%^×÷]+)\s*\??$",
                r"\bconvert\s+(?P<amount>[\d.]+)\s+(?P<from_unit>[a-zA-Z$₹]+)\s+to\s+(?P<to_unit>[a-zA-Z]+)",
            ],
            "hi_roman": [
                r"\b(?:hisaab|hisab|gin)\w*\s+(?:karo\s+)?(?P<expression>.+)",
                r"\bconvert\s+kar\w*\s+(?P<amount>[\d.]+)\s+(?P<from_unit>[a-zA-Z]+)\s+ko\s+(?P<to_unit>[a-zA-Z]+)",
                r"\b(?P<amount>[\d.]+)\s+(?P<from_unit>[a-zA-Z]+)\s+ko\s+(?P<to_unit>[a-zA-Z]+)\s*(?:me|mein|men)\s+badlo",
            ],
            "hi_deva": [
                r"\bहिसाब\s+करो\s+(?P<expression>.+)",
                r"\b(?P<amount>[\d.]+)\s+(?P<from_unit>[^\s]+)\s+को\s+(?P<to_unit>[^\s]+)\s+में\s+बदलो",
            ],
        },
        "slots": {
            "expression": {"question": "What should I calculate?",
                           "required": False},
            "amount": {"question": "How much?", "required": False},
            "from_unit": {"question": "Convert from which unit?",
                          "required": False},
            "to_unit": {"question": "Convert to which unit?", "required": False},
        },
        "run": _run_calc,
        "verify": _verify_calc,
    },
]


# ---------------------------------------------------------------------------
# public accessors
# ---------------------------------------------------------------------------


def get_powers():
    """Return the 14 Office power dicts (id/phrases/slots/run/verify?)."""
    return list(_POWERS)


def get_power(power_id):
    """Return the power dict for id, or None."""
    want = str(power_id or "").strip().lower()
    for power in _POWERS:
        if power.get("id", "").lower() == want:
            return power
    return None


def match_command(text):
    """Match voice text to a power id across en/hi_roman/hi_deva phrases.

    Returns the power id string, or None when nothing matches. Never raises.
    """
    try:
        t = " ".join(str(text or "").strip().split())
    except Exception:
        return None
    if not t:
        return None
    for power in _POWERS:
        phrases = power.get("phrases") or {}
        for lang in ("en", "hi_roman", "hi_deva"):
            for pat in phrases.get(lang) or []:
                try:
                    if re.search(pat, t, re.IGNORECASE):
                        return power["id"]
                except re.error:
                    continue
    return None


def missing_slots(power_id, params):
    """Names of required slots absent from params. Never raises."""
    power = get_power(power_id)
    if not power:
        return []
    params = params or {}
    missing = []
    for name, spec in (power.get("slots") or {}).items():
        try:
            if (spec or {}).get("required") and not str(params.get(name) or "").strip():
                missing.append(name)
        except Exception:
            continue
    return missing


def verify_power(power_id, params):
    """Run a power's verify(params) when present; True when absent."""
    power = get_power(power_id)
    if not power:
        return False
    verify = power.get("verify")
    if not callable(verify):
        return True
    try:
        return bool(verify(dict(params or {})))
    except Exception:
        return False


def run_power(power_id, params):
    """Slot-checked dispatch: missing required slots fail fast without
    touching the OS. Returns (bool, msg). Never raises."""
    power = get_power(power_id)
    if not power:
        return False, "Unknown power: %s." % power_id
    missing = missing_slots(power_id, params or {})
    if missing:
        try:
            questions = "; ".join(
                "%s (%s)" % (n, (power["slots"][n] or {}).get("question", n))
                for n in missing)
        except Exception:
            questions = ", ".join(missing)
        return False, "Missing: %s." % questions
    try:
        ok, msg = power["run"](dict(params or {}))
        return bool(ok), str(msg)
    except Exception as e:
        return False, "Error: %s." % e
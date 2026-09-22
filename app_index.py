"""Melody app indexer — auto-discovers every launchable app on this Windows PC.
Sources: Start Menu shortcuts (user + all users) + Microsoft Store AppIDs.
Writes apps_index.json (name -> launch target). Re-runs when stale or --rescan.
Config.json entries always win over auto-discovered ones.
"""
import json
import os
import subprocess
import sys

def _find_index_path():
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        local_idx = os.path.join(exe_dir, "apps_index.json")
        if os.path.exists(local_idx):
            return local_idx
        if hasattr(sys, "_MEIPASS"):
            meipass_idx = os.path.join(sys._MEIPASS, "apps_index.json")
            if os.path.exists(meipass_idx):
                return meipass_idx
        return local_idx
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "apps_index.json")

INDEX_PATH = _find_index_path()
MAX_AGE_DAYS = 7

SUFFIXES = (" ide", " app", " desktop", " for windows", " for desktop", " (64-bit)", " 64-bit")


def _lnks_in(root):
    out = []
    for dirpath, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".lnk"):
                out.append(os.path.join(dirpath, f))
    return out


def _resolve_lnk(path):
    try:
        from win32com.client import Dispatch  # pywin32, if present
        sh = Dispatch("WScript.Shell")
        return sh.CreateShortcut(path).TargetPath or ""
    except Exception:
        try:  # fallback: powershell COM (no extra deps)
            ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('"
                  + path.replace("'", "''") + "'); $s.TargetPath")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                               capture_output=True, text=True, timeout=15,
                               creationflags=flags)
            return r.stdout.strip()
        except Exception:
            return ""


def _variants(name):
    """Generate lookup keys: full, no-suffix, first token, spaceless."""
    name = " ".join(name.lower().split())
    keys = {name, name.replace("-", " ")}
    for s in SUFFIXES:
        if name.endswith(s):
            keys.add(name[: -len(s)].strip())
    first = name.split(" ")[0]
    if len(first) >= 4:
        keys.add(first)
    keys |= {k.replace(" ", "").replace("-", "") for k in list(keys)}
    return {k for k in keys if k}


def scan_start_menu():
    found = {}
    roots = [
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs",
    ]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for lnk in _lnks_in(root):
            name = os.path.splitext(os.path.basename(lnk))[0]
            if not name or name.lower() in ("desktop",):
                continue
            target = _resolve_lnk(lnk)
            if not target:
                continue
            # skip uninstallers / help links
            low = (name + " " + target).lower()
            if "uninstall" in low or "uninstal" in low:
                continue
            for key in _variants(name):
                found.setdefault(key, target)
    return found


def scan_store_apps():
    """Store/UWP apps via Get-StartApps -> launch with shell:AppsFolder\\<AppID>."""
    found = {}
    try:
        ps = "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json"
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=30)
        items = json.loads(r.stdout or "[]")
        if isinstance(items, dict):
            items = [items]
        for it in items:
            name, appid = (it.get("Name") or "").strip(), (it.get("AppID") or "").strip()
            if not name or not appid:
                continue
            target = "shell:AppsFolder\\" + appid
            for key in _variants(name):
                found.setdefault(key, target)
    except Exception as e:
        print(f"[index] store scan skipped: {e}")
    return found


def build_index():
    print("[index] scanning Start Menu + Store apps...")
    merged = {}
    merged.update(scan_store_apps())
    # .lnk/.exe targets beat shell: links for the same name
    for k, v in scan_start_menu().items():
        if k not in merged or not merged[k].startswith("shell:"):
            merged[k] = v
    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=1)
    print(f"[index] {len(merged)} aliases -> {INDEX_PATH}")
    return merged


def load_index(force_rescan=False):
    if force_rescan or not os.path.isfile(INDEX_PATH):
        return build_index()
    try:
        age_days = (__import__("time").time() - os.path.getmtime(INDEX_PATH)) / 86400
        if age_days > MAX_AGE_DAYS:
            return build_index()
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data:
            return data
    except Exception:
        pass
    return build_index()


if __name__ == "__main__":
    force = "--rescan" in sys.argv
    idx = load_index(force_rescan=force)
    for probe in ("antigravity", "notepad", "chrome", "calculator", "spotify"):
        print(f"  {probe}: {idx.get(probe, '(not found)')}")

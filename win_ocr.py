"""Melody Native Windows OCR Engine.
Uses Windows 10/11 built-in Windows.Media.Ocr WinRT runtime.
Zero extra pip dependencies, zero model downloads, 100% offline and private.
"""
import json
import os
import subprocess
import sys
import tempfile
from typing import Optional, Dict, Any, List
from PIL import Image, ImageGrab

_SCRIPT_PATH = os.path.join(tempfile.gettempdir(), "melody_win_ocr.ps1")

_PS_OCR_CODE = r'''param([string]$ImagePath)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod })[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime] | Out-Null

if (-not (Test-Path -LiteralPath $ImagePath)) {
    Write-Output '{"error":"FILE_NOT_FOUND","text":"","words":[]}'
    exit 0
}

try {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if (-not $engine) {
        Write-Output '{"error":"NO_ENGINE","text":"","words":[]}'
        exit 0
    }

    $ocrResult = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $wordList = @()
    foreach ($line in $ocrResult.Lines) {
        foreach ($w in $line.Words) {
            $wordList += @{
                text = $w.Text
                x = [int]$w.BoundingRect.X
                y = [int]$w.BoundingRect.Y
                w = [int]$w.BoundingRect.Width
                h = [int]$w.BoundingRect.Height
            }
        }
    }
    $resObj = @{
        text = [string]$ocrResult.Text
        words = $wordList
        lang = [string]$engine.RecognizerLanguage.DisplayName
    }
    Write-Output (ConvertTo-Json -Compress -Depth 4 $resObj)
} catch {
    $errObj = @{
        error = [string]$_.Exception.Message
        text = ""
        words = @()
    }
    Write-Output (ConvertTo-Json -Compress $errObj)
}
'''


def _ensure_script_file() -> str:
    """Write the PowerShell helper script to temp directory if not present."""
    if not os.path.exists(_SCRIPT_PATH):
        try:
            with open(_SCRIPT_PATH, "w", encoding="utf-8") as f:
                f.write(_PS_OCR_CODE)
        except Exception:
            pass
    return _SCRIPT_PATH


def recognize_image(img_or_path) -> Dict[str, Any]:
    """Perform native Windows OCR on a file path or PIL Image object.
    
    Returns:
        dict: {"text": str, "words": [{"text": str, "x": int, "y": int, "w": int, "h": int}], "error": str|None}
    """
    temp_path = None
    if isinstance(img_or_path, str):
        target_path = os.path.abspath(img_or_path)
    elif hasattr(img_or_path, "save"):
        # PIL Image
        fd, temp_path = tempfile.mkstemp(suffix=".png", prefix="melody_ocr_")
        os.close(fd)
        img_or_path.save(temp_path, format="PNG")
        target_path = temp_path
    else:
        return {"text": "", "words": [], "error": "Invalid image input"}

    script = _ensure_script_file()
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    cmd = [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        script,
        "-ImagePath",
        target_path,
    ]

    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=creationflags,
            encoding="utf-8",
            errors="replace",
        )
        out = (res.stdout or "").strip()
        if not out:
            return {"text": "", "words": [], "error": res.stderr.strip() or "Empty output"}
        data = json.loads(out)
        return data
    except Exception as e:
        return {"text": "", "words": [], "error": str(e)}
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass


def grab_screen_and_ocr(bbox: Optional[tuple] = None) -> Dict[str, Any]:
    """Capture screen (or a bounding region) and run native Windows OCR.
    
    Args:
        bbox: Optional tuple (left, top, right, bottom)
    Returns:
        dict: {"text": str, "words": list, "bbox": tuple|None}
    """
    try:
        img = ImageGrab.grab(bbox=bbox)
    except Exception as e:
        return {"text": "", "words": [], "error": f"Screen capture failed: {e}"}

    result = recognize_image(img)
    # If bbox was passed, adjust word coordinates to absolute desktop space
    if bbox and result.get("words"):
        offset_x, offset_y = bbox[0], bbox[1]
        for w in result["words"]:
            w["x"] += offset_x
            w["y"] += offset_y
    return result


def find_text_on_screen(query: str, bbox: Optional[tuple] = None) -> Optional[Dict[str, int]]:
    """Search the screen for target text (case-insensitive substring match).
    
    Returns:
        dict with center click coordinates {"x": center_x, "y": center_y, "matched": word_text}
        or None if not found.
    """
    query = query.strip().lower()
    if not query:
        return None

    ocr_data = grab_screen_and_ocr(bbox=bbox)
    words: List[Dict[str, Any]] = ocr_data.get("words", [])
    if not words:
        return None

    # 1. Exact or substring match in individual words
    for w in words:
        w_text = w.get("text", "").strip().lower()
        if query == w_text or (len(query) >= 3 and query in w_text):
            return {
                "x": w["x"] + (w["w"] // 2),
                "y": w["y"] + (w["h"] // 2),
                "matched": w.get("text", ""),
            }

    # 2. Multi-word phrase search across consecutive words
    full_text = ocr_data.get("text", "").lower()
    if query in full_text:
        # Find first word that matches the beginning of query
        first_token = query.split()[0]
        for w in words:
            if first_token in w.get("text", "").strip().lower():
                return {
                    "x": w["x"] + (w["w"] // 2),
                    "y": w["y"] + (w["h"] // 2),
                    "matched": query,
                }

    return None

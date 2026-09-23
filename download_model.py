"""Download the small offline English Vosk model (~40MB)."""
import os
import sys
import urllib.request
import zipfile

URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"


def get_model_base_dir() -> str:
    """Return model directory path, respecting PyInstaller frozen executable path."""
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), "model")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "model")


def main():
    base = get_model_base_dir()
    zip_path = os.path.join(base, "model.zip")
    dest = os.path.join(base, "vosk-model-small-en-us-0.15")

    os.makedirs(base, exist_ok=True)
    if os.path.isdir(dest):
        print(f"[ok] model already present at {dest}")
        return
    print(f"[melody] downloading model (~40MB) from {URL} ...")
    urllib.request.urlretrieve(URL, zip_path)
    print("[melody] extracting ...")
    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(base)
    if os.path.exists(zip_path):
        try:
            os.remove(zip_path)
        except Exception:
            pass
    print(f"[ok] model ready at {dest}")


if __name__ == "__main__":
    main()

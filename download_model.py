"""Download the small offline English Vosk model (~40MB)."""
import os
import urllib.request
import zipfile

URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
BASE = os.path.join(os.path.dirname(__file__), "model")
ZIP_PATH = os.path.join(BASE, "model.zip")
DEST = os.path.join(BASE, "vosk-model-small-en-us-0.15")

def main():
    os.makedirs(BASE, exist_ok=True)
    if os.path.isdir(DEST):
        print(f"[ok] model already present at {DEST}")
        return
    print(f"[melody] downloading model (~40MB) from {URL} ...")
    urllib.request.urlretrieve(URL, ZIP_PATH)
    print("[melody] extracting ...")
    with zipfile.ZipFile(ZIP_PATH, "r") as z:
        z.extractall(BASE)
    os.remove(ZIP_PATH)
    print(f"[ok] model ready at {DEST}")

if __name__ == "__main__":
    main()

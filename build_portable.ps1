$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectDir

python -m PyInstaller `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --name Melody `
  --icon "melody_logo.ico" `
  --add-data "config.json;." `
  --add-data "apps_index.json;." `
  --add-data "melody_logo.png;." `
  --add-data "melody_logo.ico;." `
  --add-binary "cloudflared.exe;." `
  --hidden-import melody_logo_data `
  --hidden-import actions `
  --hidden-import brain `
  --hidden-import jev `
  --hidden-import qrcode `
  --hidden-import qrcode.image.pil `
  --hidden-import PIL.Image `
  --hidden-import PIL.ImageTk `
  --hidden-import PIL.ImageGrab `
  --hidden-import pygetwindow `
  --hidden-import win32gui `
  --hidden-import win32con `
  --hidden-import win32process `
  --hidden-import win32com.client `
  --hidden-import pyperclip `
  --hidden-import pyttsx3.drivers `
  --hidden-import pyttsx3.drivers.sapi5 `
  --hidden-import capabilities `
  --hidden-import searchable_app `
  --hidden-import verification `
  --hidden-import video_editor `
  --hidden-import color_grade `
  --hidden-import win_ocr `
  --hidden-import telemetry `
  --collect-all customtkinter `
  --exclude-module faster_whisper `
  --exclude-module sounddevice `
  --exclude-module vosk `
  --exclude-module azure `
  portable_remote.py

if ($LASTEXITCODE -ne 0) {
  throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

# Duplicate to MelodyRemote.exe as well so both filenames are available
Copy-Item (Join-Path $ProjectDir "dist\Melody.exe") (Join-Path $ProjectDir "dist\MelodyRemote.exe") -Force

# Refresh Windows Explorer shell icon cache
python -c "import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)"

Write-Host ""
Write-Host "Portable GUI build created at:"
Write-Host (Join-Path $ProjectDir "dist\Melody.exe")
Write-Host (Join-Path $ProjectDir "dist\MelodyRemote.exe")

# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['portable_remote.py'],
    pathex=[],
    binaries=[('cloudflared.exe', '.')],
    datas=[('config.json', '.'), ('melody_logo.png', '.'), ('melody_logo.ico', '.')] + ([('model', 'model')] if os.path.isdir('model') else []),
    hiddenimports=['melody_logo_data', 'actions', 'brain', 'jev', 'qrcode', 'qrcode.image.pil', 'PIL.Image', 'PIL.ImageTk', 'PIL.ImageGrab', 'pygetwindow', 'win32gui', 'win32con', 'win32process', 'win32com.client', 'pyperclip', 'pyttsx3.drivers', 'pyttsx3.drivers.sapi5', 'capabilities', 'searchable_app', 'verification', 'video_editor', 'color_grade', 'win_ocr', 'telemetry'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['faster_whisper', 'sounddevice', 'vosk', 'azure'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Melody',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['melody_logo.ico'],
)

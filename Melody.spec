# -*- mode: python ; coding: utf-8 -*-
import os
import sys
from PyInstaller.utils.hooks import collect_all

datas = [
    ('melody_logo.png', '.'),
    ('melody_logo.ico', '.'),
    ('vocab.json', '.'),
]
if os.path.exists('config.json'):
    datas.append(('config.json', '.'))
if os.path.isdir('model'):
    datas.append(('model', 'model'))

binaries = []
if os.path.exists('cloudflared.exe'):
    binaries.append(('cloudflared.exe', '.'))

hiddenimports = [
    'melody_logo_data',
    'portable_remote',
    'actions',
    'brain',
    'jev',
    'gui',
    'customtkinter',
    'qrcode',
    'qrcode.image.pil',
    'PIL.Image',
    'PIL.ImageTk',
    'PIL.ImageGrab',
    'pygetwindow',
    'win32gui',
    'win32con',
    'win32process',
    'win32com.client',
    'pyperclip',
    'pyttsx3.drivers',
    'pyttsx3.drivers.sapi5',
    'capabilities',
    'searchable_app',
    'verification',
    'video_editor',
    'color_grade',
    'win_ocr',
    'telemetry',
    'stt_vocab',
    'stt_filter',
    'download_model',
    'phone_server',
    'sounddevice',
    '_sounddevice_data',
    'faster_whisper',
    'ctranslate2',
    'vosk',
    'operators',
    'compound_goals',
    'powers',
    'powers.browser',
    'powers.comms',
    'powers.creative',
    'powers.dev',
    'powers.media',
    'powers.office',
    'powers.smart',
    'powers.system',
    'powers.windows',
]

for pkg in ['customtkinter', 'faster_whisper', 'ctranslate2', 'sounddevice', '_sounddevice_data', 'vosk']:
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception:
        pass

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['azure'],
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

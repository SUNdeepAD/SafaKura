# -*- mode: python ; coding: utf-8 -*-
import sys, os
from pathlib import Path

block_cipher = None

# ── Collect customtkinter assets (themes, images, fonts) ──────────
ctk_path = "/Users/sundeepad/.safakura_venv/lib/python3.12/site-packages/customtkinter"

added_files = [
    (ctk_path, "customtkinter"),
]

# ── Add LavaSR if installed ────────────────────────────────────────
lavasr_path = "/Users/sundeepad/.safakura_venv/lib/python3.12/site-packages/LavaSR"
if lavasr_path:
    added_files.append((lavasr_path, "LavaSR"))

# ── Hidden imports required for dynamic plugin loading ─────────────
hidden = [
    "customtkinter",
    "tkinter",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "soundfile",
    "sounddevice",
    "numpy",
    "threading",
    "torch",
    "torch.backends.mps",
    "cffi",
    "_cffi_backend",
]

a = Analysis(
    ["/Volumes/SUNdeepAD 1/Sundeepad_Softwares/Safakura_01/app.py"],
    pathex=["/Volumes/SUNdeepAD 1/Sundeepad_Softwares/Safakura_01"],
    binaries=[],
    datas=added_files,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=["/Volumes/SUNdeepAD 1/Sundeepad_Softwares/Safakura_01/rthook_safakura.py"],
    excludes=["matplotlib", "IPython", "jupyter", "PIL", "PyQt5", "PyQt6"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Safakura",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,            # UPX breaks MPS dylibs
    console=False,        # no terminal window
    disable_windowed_traceback=False,
    argv_emulation=False, # True crashes on macOS Sonoma/Tahoe via Finder launch
    target_arch=None,     # native arch (arm64 on M2)
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Safakura",
)

app = BUNDLE(
    coll,
    name="Safakura.app",
    icon="/Volumes/SUNdeepAD 1/Sundeepad_Softwares/Safakura_01/icon.icns" if os.path.exists("/Volumes/SUNdeepAD 1/Sundeepad_Softwares/Safakura_01/icon.icns") else None,
    bundle_identifier="com.safakura.app",
    info_plist={
        "CFBundleName":                "Safakura",
        "CFBundleDisplayName":         "Safakura",
        "CFBundleIdentifier":          "com.safakura.app",
        "CFBundleVersion":             "1.0.0",
        "CFBundleShortVersionString":  "1.0.0",
        "NSHighResolutionCapable":     True,
        "NSMicrophoneUsageDescription": "Safakura needs microphone access for audio processing.",
        "NSSupportsSuddenTermination": True,
        "LSMinimumSystemVersion":      "13.0",
        "LSApplicationCategoryType":   "public.app-category.music",
        "NSRequiresAquaSystemAppearance": False,
    },
)

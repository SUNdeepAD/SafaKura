#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
#  Safakura — macOS Standalone App Builder
#  Packages app.py into a self-contained .app bundle + DMG
#  macOS Tahoe · Apple Silicon M2
# ─────────────────────────────────────────────────────────────────
set -e

VENV_DIR="$HOME/.safakura_venv"
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="Safakura"
BUNDLE_ID="com.safakura.app"
DIST_DIR="$REPO_DIR/dist"
BUILD_DIR="$REPO_DIR/build"

# ─── Colours ──────────────────────────────────────────────────────
RED='\033[0;31m'; ORANGE='\033[0;33m'; GREEN='\033[0;32m'
CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'

echo ""
echo -e "${BOLD}🌸  Safakura — App Builder${NC}"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ─── Guard: setup must have run first ─────────────────────────────
if [ ! -d "$VENV_DIR" ]; then
    echo -e "${RED}❌  Virtual environment not found.${NC}"
    echo "    Run ./setup.sh first, then re-run this script."
    exit 1
fi

source "$VENV_DIR/bin/activate"
echo -e "${GREEN}✓${NC}  Virtual environment activated"

# ─── Install PyInstaller ───────────────────────────────────────────
echo -e "${CYAN}→${NC}  Ensuring PyInstaller is installed…"
pip install pyinstaller --quiet

# ─── Install create-dmg (optional, via Homebrew) ──────────────────
CREATE_DMG=false
if command -v create-dmg &>/dev/null; then
    CREATE_DMG=true
    echo -e "${GREEN}✓${NC}  create-dmg found — DMG will be built"
else
    echo -e "${ORANGE}⚠${NC}  create-dmg not found — skipping DMG"
    echo "    Install with: brew install create-dmg"
fi

# ─── Generate app icon if not present ─────────────────────────────
ICON_PATH="$REPO_DIR/icon.icns"
if [ ! -f "$ICON_PATH" ]; then
    echo -e "${CYAN}→${NC}  Generating placeholder icon…"
    ICONSET_DIR="$REPO_DIR/AppIcon.iconset"
    mkdir -p "$ICONSET_DIR"

    python3 - <<'PYEOF'
import os, struct, zlib, math

def make_png(size, color=(255, 255, 255), bg=(13, 13, 15)):
    """Generate a minimal valid PNG: coloured circle on dark background."""
    import zlib, struct

    w = h = size
    raw = []
    cx = cy = size / 2
    r  = size * 0.42

    for y in range(h):
        row = b"\x00"                           # filter byte
        for x in range(w):
            dist = math.sqrt((x - cx)**2 + (y - cy)**2)
            if dist <= r:
                # simple radial gradient: lighter in centre
                t   = 1 - dist / r
                ri  = int(color[0] + (255 - color[0]) * t * 0.25)
                gi  = int(color[1] + (255 - color[1]) * t * 0.25)
                bi  = int(color[2] + (255 - color[2]) * t * 0.25)
                row += bytes([ri, gi, bi, 255])
            else:
                row += bytes([bg[0], bg[1], bg[2], 255])
        raw.append(row)

    def chunk(tag, data):
        c = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", c)

    raw_bytes = b"".join(raw)
    png  = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw_bytes, 9))
    png += chunk(b"IEND", b"")
    return png

import math
iconset = os.path.join(os.path.dirname(os.path.abspath(__file__ if '__file__' in dir() else '.')), "AppIcon.iconset")
# __file__ is not set in -c mode; use env var instead
import os
iconset = os.environ.get("ICONSET_DIR", "AppIcon.iconset")

sizes = [16, 32, 64, 128, 256, 512, 1024]
for s in sizes:
    png = make_png(s)
    name = f"icon_{s}x{s}.png"
    if s <= 512:
        open(os.path.join(iconset, name), "wb").write(png)
    # @2x variants
    if s >= 32:
        open(os.path.join(iconset, f"icon_{s//2}x{s//2}@2x.png"), "wb").write(png)
PYEOF

    ICONSET_DIR="$REPO_DIR/AppIcon.iconset" python3 - <<'PYEOF'
import os, struct, zlib, math

def make_png(size):
    color = (255, 255, 255); bg = (13, 13, 15)
    w = h = size; raw = []
    cx = cy = size / 2; r = size * 0.42
    for y in range(h):
        row = b"\x00"
        for x in range(w):
            dist = math.sqrt((x - cx)**2 + (y - cy)**2)
            if dist <= r:
                t = 1 - dist / r
                c = [int(color[i] + (255 - color[i]) * t * 0.25) for i in range(3)]
                row += bytes(c + [255])
            else:
                row += bytes(list(bg) + [255])
        raw.append(row)
    def chunk(tag, data):
        c = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", c)
    raw_bytes = b"".join(raw)
    png  = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw_bytes, 9))
    png += chunk(b"IEND", b"")
    return png

iconset = os.environ["ICONSET_DIR"]
pairs = [(16,1),(16,2),(32,1),(32,2),(128,1),(128,2),(256,1),(256,2),(512,1),(512,2)]
for base, scale in pairs:
    size = base * scale
    suffix = f"@{scale}x" if scale == 2 else ""
    fname  = f"icon_{base}x{base}{suffix}.png"
    open(os.path.join(iconset, fname), "wb").write(make_png(size))
PYEOF

    iconutil -c icns "$ICONSET_DIR" -o "$ICON_PATH" 2>/dev/null \
        && echo -e "${GREEN}✓${NC}  Icon generated" \
        || echo -e "${ORANGE}⚠${NC}  iconutil failed — building without custom icon"
    rm -rf "$ICONSET_DIR"
fi

# ─── Locate customtkinter data (must be bundled manually) ─────────
CTK_PATH=$(python3 -c "import customtkinter; import os; print(os.path.dirname(customtkinter.__file__))")
echo -e "${GREEN}✓${NC}  customtkinter found at: $CTK_PATH"

# ─── Locate LavaSR ────────────────────────────────────────────────
LAVASR_PATH=$(python3 -c "import LavaSR; import os; print(os.path.dirname(LavaSR.__file__))" 2>/dev/null || true)
LAVASR_ADD=""
if [ -n "$LAVASR_PATH" ]; then
    echo -e "${GREEN}✓${NC}  LavaSR found at: $LAVASR_PATH"
    LAVASR_ADD="--add-data \"$LAVASR_PATH:LavaSR\""
else
    echo -e "${ORANGE}⚠${NC}  LavaSR not found in venv — model will download at runtime"
fi

# ─── Write runtime hook ───────────────────────────────────────────
HOOK_FILE="$REPO_DIR/rthook_safakura.py"
echo -e "${CYAN}→${NC}  Writing runtime hook…"
cat > "$HOOK_FILE" <<'HOOKEOF'
"""
Runtime hook — runs before any app code.
Suppresses Tk's interactive console window, which crashes on macOS 26 Tahoe
(Finder/launchd launch) due to a new NSMenuItem assertion in AppKit.
"""
import os, sys

if getattr(sys, "frozen", False):
    # Ensure HOME is set (launchd strips it occasionally)
    if "HOME" not in os.environ:
        import pwd
        os.environ["HOME"] = pwd.getpwuid(os.getuid()).pw_dir

    # Tell Tcl/Tk this is NOT an interactive session — prevents console creation
    os.environ["TERM"] = "dumb"

    # Override TCL_LIBRARY to a patched copy where console.tcl is neutralised.
    # We do this here so it's set before _tkinter is imported.
    bundle   = os.path.dirname(sys.executable)          # .app/Contents/MacOS
    contents = os.path.dirname(bundle)                  # .app/Contents
    # PyInstaller places Tcl lib under Contents/Frameworks or Contents/MacOS
    for candidate in (
        os.path.join(contents, "Frameworks", "tk"),
        os.path.join(bundle, "tk"),
        os.environ.get("TK_LIBRARY", ""),
    ):
        if candidate and os.path.isdir(candidate):
            os.environ.setdefault("TK_LIBRARY", candidate)
            break
HOOKEOF
echo -e "${GREEN}✓${NC}  Runtime hook written"

# ─── Write PyInstaller spec ────────────────────────────────────────
SPEC_FILE="$REPO_DIR/Safakura.spec"
echo -e "${CYAN}→${NC}  Writing PyInstaller spec…"

cat > "$SPEC_FILE" <<SPECEOF
# -*- mode: python ; coding: utf-8 -*-
import sys, os
from pathlib import Path

block_cipher = None

# ── Collect customtkinter assets (themes, images, fonts) ──────────
ctk_path = "${CTK_PATH}"

added_files = [
    (ctk_path, "customtkinter"),
]

# ── Add LavaSR if installed ────────────────────────────────────────
lavasr_path = "${LAVASR_PATH}"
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
    ["${REPO_DIR}/app.py"],
    pathex=["${REPO_DIR}"],
    binaries=[],
    datas=added_files,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=["${REPO_DIR}/rthook_safakura.py"],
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
    name="${APP_NAME}",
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
    name="${APP_NAME}",
)

app = BUNDLE(
    coll,
    name="${APP_NAME}.app",
    icon="${ICON_PATH}" if os.path.exists("${ICON_PATH}") else None,
    bundle_identifier="${BUNDLE_ID}",
    info_plist={
        "CFBundleName":                "${APP_NAME}",
        "CFBundleDisplayName":         "${APP_NAME}",
        "CFBundleIdentifier":          "${BUNDLE_ID}",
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
SPECEOF

echo -e "${GREEN}✓${NC}  Spec written: Safakura.spec"

# ─── Clean old build artefacts ─────────────────────────────────────
echo -e "${CYAN}→${NC}  Cleaning previous build…"
rm -rf "$DIST_DIR" "$BUILD_DIR"

# ─── Run PyInstaller ───────────────────────────────────────────────
echo ""
echo -e "${BOLD}→  Running PyInstaller…${NC}"
echo "   (This may take 2–5 minutes on first run)"
echo ""

cd "$REPO_DIR"
pyinstaller "$SPEC_FILE" \
    --noconfirm \
    --log-level WARN

APP_PATH="$DIST_DIR/${APP_NAME}.app"

if [ ! -d "$APP_PATH" ]; then
    echo -e "${RED}❌  Build failed — .app bundle not found at:${NC}"
    echo "    $APP_PATH"
    exit 1
fi

echo ""
echo -e "${GREEN}✓  .app bundle created:${NC}"
echo "   $APP_PATH"

# ─── CRITICAL: Patch console.tcl for macOS 26 Tahoe compatibility ─
# Tk 8.6's interactive console window creates NSMenuItems with arguments
# that now violate a new AppKit assertion in macOS 26 (Tahoe).
# The crash ONLY fires when launched via Finder/launchd (full AppKit context).
# Fix: neutralise console.tcl so Tk never attempts to build the console UI.
echo -e "${CYAN}→${NC}  Patching Tk console for macOS 26 Tahoe compatibility…"
CONSOLE_TCL=$(find "$APP_PATH" -name "console.tcl" 2>/dev/null | head -1)
if [ -n "$CONSOLE_TCL" ]; then
    # Prepend a proc stub that replaces the real ConsoleInit.
    # The real proc is defined later in the same file, but proc redefinition
    # is silent in Tcl — the LAST definition wins, so we append instead.
    cat >> "$CONSOLE_TCL" <<'TCLPATCH'

# ── macOS 26 Tahoe compatibility patch (injected by build.sh) ─────
# Redefine ConsoleInit to a no-op so the console window (and its
# menu bar) is never created. This prevents the NSMenuItem assertion crash.
proc ::tk::ConsoleInit {} {
    # no-op: console window disabled for macOS 26 compatibility
}
proc ::tk::console::Init {} {
    # no-op
}
TCLPATCH
    echo -e "${GREEN}✓${NC}  Patched: $CONSOLE_TCL"
else
    echo -e "${ORANGE}⚠${NC}  console.tcl not found in bundle — patch skipped"
    echo "   (App may still crash on macOS 26 Tahoe; rebuild and check dist/)"
fi

# ─── Ad-hoc code sign (lets Gatekeeper open unsigned apps) ────────
echo -e "${CYAN}→${NC}  Signing with ad-hoc identity…"
codesign --deep --force --sign - "$APP_PATH" 2>/dev/null \
    && echo -e "${GREEN}✓${NC}  Ad-hoc signed" \
    || echo -e "${ORANGE}⚠${NC}  codesign failed — you may need to right-click → Open"

# ─── Optional: remove quarantine attribute ─────────────────────────
xattr -rd com.apple.quarantine "$APP_PATH" 2>/dev/null || true

# ─── Build DMG ─────────────────────────────────────────────────────
DMG_PATH="$DIST_DIR/${APP_NAME}.dmg"

if [ "$CREATE_DMG" = true ]; then
    echo -e "${CYAN}→${NC}  Building DMG installer…"
    create-dmg \
        --volname "${APP_NAME}" \
        --volicon "$ICON_PATH" \
        --window-pos 200 120 \
        --window-size 660 400 \
        --icon-size 128 \
        --icon "${APP_NAME}.app" 160 185 \
        --hide-extension "${APP_NAME}.app" \
        --app-drop-link 500 185 \
        --background-color "#0D0D0F" \
        --text-size 13 \
        "$DMG_PATH" \
        "$DIST_DIR/" 2>/dev/null \
    && echo -e "${GREEN}✓${NC}  DMG built: $DMG_PATH" \
    || echo -e "${ORANGE}⚠${NC}  DMG creation failed (app still usable without it)"
else
    # Fallback: simple hdiutil DMG
    echo -e "${CYAN}→${NC}  Building simple DMG (hdiutil)…"
    hdiutil create \
        -volname "${APP_NAME}" \
        -srcfolder "$DIST_DIR/${APP_NAME}.app" \
        -ov -format UDZO \
        "$DMG_PATH" 2>/dev/null \
    && echo -e "${GREEN}✓${NC}  DMG built: $DMG_PATH" \
    || echo -e "${ORANGE}⚠${NC}  hdiutil DMG skipped"
fi

# ─── Summary ───────────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo -e "${GREEN}${BOLD}✅  Build complete!${NC}"
echo ""
echo -e "  ${BOLD}App bundle:${NC}  $APP_PATH"
[ -f "$DMG_PATH" ] && echo -e "  ${BOLD}Installer:${NC}   $DMG_PATH"
echo ""
echo "  To launch:  open \"$APP_PATH\""
echo ""

# ─── Generate quarantine-fix.command for recipients ───────────────
# When you zip and share the .app or DMG, macOS re-applies the
# quarantine flag on the recipient's machine. This helper script lets
# them double-click to clear it without needing Terminal knowledge.
FIX_CMD="$DIST_DIR/Open Safakura (First Time).command"
cat > "$FIX_CMD" <<'FIXEOF'
#!/usr/bin/env bash
# Double-click this file the FIRST time you receive Safakura.
# It removes the macOS quarantine flag so the app opens normally.
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_PATH="$APP_DIR/Safakura.app"
if [ ! -d "$APP_PATH" ]; then
    osascript -e 'display alert "Safakura.app not found" message "Make sure this file is in the same folder as Safakura.app." as warning'
    exit 1
fi
xattr -rd com.apple.quarantine "$APP_PATH" 2>/dev/null || true
codesign --deep --force --sign - "$APP_PATH" 2>/dev/null || true
osascript -e 'display notification "Safakura is ready to open!" with title "Safakura Setup Complete"'
open "$APP_PATH"
FIXEOF
chmod +x "$FIX_CMD"
echo -e "${GREEN}✓${NC}  Created: \"Open Safakura (First Time).command\""
echo "   → Share the DMG (or zip dist/ folder) with this helper inside."
echo ""
echo -e "${ORANGE}ℹ  Sharing tip:${NC}"
echo "   Recipients should double-click 'Open Safakura (First Time).command'"
echo "   on first launch. After that, Safakura.app opens normally."
echo "   The model (~50 MB) downloads from HuggingFace on first use."
echo ""

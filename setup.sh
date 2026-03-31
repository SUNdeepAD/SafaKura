#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
#  Qualitalk — Setup Script
#  macOS Tahoe · Apple Silicon M2
# ─────────────────────────────────────────────────────────────────
set -e

VENV_DIR="$HOME/.safakura_venv"

echo ""
echo "🌸 Safakura — Setup"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Python check
if ! command -v python3 &>/dev/null; then
    echo "❌  Python 3 not found. Install via: brew install python"
    exit 1
fi
echo "✓  Python $(python3 --version | awk '{print $2}')"

# Create venv
if [ ! -d "$VENV_DIR" ]; then
    echo "→  Creating virtual environment…"
    python3 -m venv "$VENV_DIR"
else
    echo "✓  Virtual environment exists"
fi

source "$VENV_DIR/bin/activate"

echo "→  Upgrading pip…"
pip install --upgrade pip --quiet

echo "→  Installing GUI & audio libraries…"
pip install customtkinter soundfile numpy sounddevice --quiet

echo "→  Installing LavaSR…"
pip install "git+https://github.com/ysharma3501/LavaSR.git" --quiet

echo "→  Checking MPS (Apple Neural Engine)…"
python3 - <<'EOF'
import torch
if torch.backends.mps.is_available():
    print("✓  MPS available — M2 GPU acceleration enabled!")
elif torch.backends.mps.is_built():
    print("⚠  MPS built but unavailable — using CPU")
else:
    print("⚠  MPS not built — using CPU")
EOF

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "✅  Setup complete!"
echo ""
echo "Launch with:  ./run.sh  (or build a distributable with ./build.sh)"
echo ""

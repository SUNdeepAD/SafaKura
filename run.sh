#!/usr/bin/env bash
VENV_DIR="$HOME/.safakura_venv"
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ ! -d "$VENV_DIR" ]; then
    echo "❌  Run ./setup.sh first."
    exit 1
fi

source "$VENV_DIR/bin/activate"
cd "$REPO_DIR"
exec python3 app.py

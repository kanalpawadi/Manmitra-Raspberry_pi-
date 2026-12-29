#!/usr/bin/env bash
# Launcher for Raspberry Pi / Linux (works from any folder)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/device" || exit 1

if [ ! -x "$SCRIPT_DIR/.venv/bin/python" ]; then
    echo "Virtual environment not found at $SCRIPT_DIR/.venv"
    echo "Run:  bash $SCRIPT_DIR/scripts/setup_pi.sh"
    read -r -p "Press Enter to close..."
    exit 1
fi

"$SCRIPT_DIR/.venv/bin/python" -m mannmitra
EXIT_CODE=$?
if [ $EXIT_CODE -ne 0 ]; then
    echo ""
    echo "MannMitra exited with error code $EXIT_CODE."
    read -r -p "Press Enter to close..."
fi

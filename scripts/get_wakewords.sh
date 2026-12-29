#!/usr/bin/env bash
# One-time download for the extra wake words (hello, hi, hey, namaste, namaskar): Vosk + a 36 MB speech model.
# Safe to run again: it continues an interrupted download and skips what is already there.
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=vosk-model-small-en-in-0.4
DATA=device/data
ZIP="$DATA/$NAME.zip"
mkdir -p "$DATA"

.venv/bin/python -c "import vosk" 2>/dev/null || .venv/bin/pip install "vosk>=0.3.45"

if [ ! -d "$DATA/$NAME/graph" ]; then
    echo "Downloading the speech model (36 MB, the site can be slow)..."
    for try in 1 2 3 4 5 6 7 8 9 10; do
        curl -fL -C - --connect-timeout 15 --speed-limit 1000 --speed-time 30 -o "$ZIP" \
            "https://alphacephei.com/vosk/models/$NAME.zip" || true
        if .venv/bin/python -m zipfile -t "$ZIP" >/dev/null 2>&1; then break; fi
        echo "Connection dropped, continuing (try $try of 10)..."
        sleep 3
    done
    rm -rf "$DATA/unpack"
    .venv/bin/python -m zipfile -e "$ZIP" "$DATA/unpack"
    rm -rf "${DATA:?}/$NAME"
    mv "$DATA/unpack/$NAME" "$DATA/$NAME"   # only a complete model gets the final name
    rm -rf "$DATA/unpack" "$ZIP"
fi
echo "WAKE WORDS READY"

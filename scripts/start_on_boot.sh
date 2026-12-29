#!/usr/bin/env bash
# Run by the mannmitra service at power-on: waits briefly for the mic, speaker and internet, then starts.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/device/data/mannmitra.log"
[ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 2000000 ] && : > "$LOG"   # keep the log small
echo "=== MannMitra starting: $(date) ==="

# wait_for SECONDS COMMAND...: try once a second, and carry on anyway when the time is over
wait_for() {
    local seconds=$1; shift
    for _ in $(seq "$seconds"); do "$@" && return 0; sleep 1; done
    return 1
}
mic_ready()   { pactl list sources short 2>/dev/null | grep -qE 'alsa_input|bluez_input'; }
# The Pi has no clock battery: until the internet sets the time, secure connections fail.
clock_ready() { [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; }

wait_for 30 mic_ready   || echo "No microphone found yet"
bash "$ROOT/scripts/bt_mic.sh"
wait_for 30 clock_ready || echo "No internet yet: starting anyway, it connects when Wi-Fi is back"

cd "$ROOT/device" || exit 2
exec "$ROOT/.venv/bin/python" -m mannmitra run --mode wakeword

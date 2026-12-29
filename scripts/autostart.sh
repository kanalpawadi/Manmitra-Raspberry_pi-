#!/usr/bin/env bash
# Start MannMitra by itself whenever the Raspberry Pi gets power.
#   bash scripts/autostart.sh on       turn on (and start now)
#   bash scripts/autostart.sh off      turn off (and stop now)
#   bash scripts/autostart.sh status   is it running? show the last log lines
#   bash scripts/autostart.sh enable   turn on without starting now (used by setup_pi.sh)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNIT="$HOME/.config/systemd/user/mannmitra.service"
LOG="$ROOT/device/data/mannmitra.log"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

enable() {
    if [ "$ROOT" != "$HOME/MannMitra" ]; then
        echo "The project must be in $HOME/MannMitra (it is in $ROOT)"; exit 1
    fi
    mkdir -p "$(dirname "$UNIT")" "$ROOT/device/data" "$HOME/.config/wireplumber/wireplumber.conf.d"
    rm -f "$HOME/.config/autostart/mannmitra.desktop"   # the older way of starting; two copies would clash
    cp "$ROOT/scripts/mannmitra.service" "$UNIT"
    # Allow Bluetooth sound even when nobody is logged in on a screen.
    cat > "$HOME/.config/wireplumber/wireplumber.conf.d/50-mannmitra-bluetooth.conf" <<'CONF'
wireplumber.profiles = {
  main = {
    monitor.bluez.seat-monitoring = disabled
  }
}
CONF
    # A trusted Bluetooth speaker reconnects by itself: trust the one connected now.
    for mac in $(bluetoothctl devices Connected 2>/dev/null | awk '{print $2}'); do
        bluetoothctl trust "$mac" >/dev/null 2>&1 && echo "Bluetooth device $mac will reconnect by itself"
    done
    sudo loginctl enable-linger "$USER"                 # start at power-on, before any login
    systemctl --user daemon-reload
    systemctl --user enable mannmitra.service
}

case "${1:-}" in
    enable) enable ;;
    on)
        enable
        systemctl --user restart mannmitra.service
        echo "AUTOSTART ON: MannMitra is starting now, and will start whenever the Pi gets power."
        ;;
    off)
        systemctl --user disable --now mannmitra.service
        echo "AUTOSTART OFF"
        ;;
    status)
        echo "Starts at power-on: $(systemctl --user is-enabled mannmitra.service 2>/dev/null || true)"
        echo "Running now:        $(systemctl --user is-active mannmitra.service 2>/dev/null || true)"
        echo "--- last log lines"
        tail -n 25 "$LOG" 2>/dev/null || echo "(no log yet)"
        ;;
    *) sed -n '2,6p' "$0"; exit 1 ;;
esac

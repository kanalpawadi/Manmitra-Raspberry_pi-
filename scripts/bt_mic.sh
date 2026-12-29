#!/usr/bin/env bash
# Choose the microphone and speaker. Run at login before MannMitra starts (scripts/mannmitra.desktop).
#   - A trusted Bluetooth headset that is switched on is used first (its mic is turned on).
#   - Otherwise: the USB microphone, and a USB speaker or the 3.5 mm jack.

for mac in $(bluetoothctl devices Trusted 2>/dev/null | awk '{print $2}'); do
    timeout 10 bluetoothctl connect "$mac" >/dev/null 2>&1
done
sleep 3

card=$(pactl list cards short 2>/dev/null | awk '/bluez_card/{print $2; exit}')
if [ -n "$card" ]; then
    pactl set-card-profile "$card" headset-head-unit-msbc 2>/dev/null \
        || pactl set-card-profile "$card" headset-head-unit 2>/dev/null
    sleep 1
fi

first() { pactl list "$1" short 2>/dev/null | awk -v p="$2" '$2 ~ p {print $2; exit}'; }

src=$(first sources '^bluez_input')
[ -n "$src" ] || src=$(first sources '^alsa_input')
sink=$(first sinks '^bluez_output')
[ -n "$sink" ] || sink=$(first sinks '^alsa_output[.]usb')
[ -n "$sink" ] || sink=$(first sinks 'mailbox')

[ -n "$src" ] && pactl set-default-source "$src"
[ -n "$sink" ] && pactl set-default-sink "$sink"
echo "Mic: ${src:-none}"
echo "Speaker: ${sink:-none}"
exit 0

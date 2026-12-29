#!/usr/bin/env bash
# Choose the microphone and speaker. Run at power-on before MannMitra starts (scripts/start_on_boot.sh).
#   - Mic: the USB microphone if there is one, otherwise a Bluetooth headset's mic.
#   - Speaker: a trusted Bluetooth speaker that is switched on, otherwise USB or the 3.5 mm jack.

for mac in $(bluetoothctl devices Trusted 2>/dev/null | awk '{print $2}'); do
    timeout 10 bluetoothctl connect "$mac" >/dev/null 2>&1
done
sleep 3

# A Bluetooth headset's mic lowers its sound quality, so it is only turned on without a USB mic.
usb_mic=$(pactl list sources short 2>/dev/null | awk '$2 ~ /^alsa_input/{print $2; exit}')
card=$(pactl list cards short 2>/dev/null | awk '/bluez_card/{print $2; exit}')
if [ -n "$card" ] && [ -z "$usb_mic" ]; then
    pactl set-card-profile "$card" headset-head-unit-msbc 2>/dev/null \
        || pactl set-card-profile "$card" headset-head-unit 2>/dev/null
    sleep 1
fi

first() { pactl list "$1" short 2>/dev/null | awk -v p="$2" '$2 ~ p {print $2; exit}'; }

src=$usb_mic
[ -n "$src" ] || src=$(first sources '^bluez_input')
sink=$(first sinks '^bluez_output')
[ -n "$sink" ] || sink=$(first sinks '^alsa_output[.]usb')
[ -n "$sink" ] || sink=$(first sinks 'mailbox')

[ -n "$src" ] && pactl set-default-source "$src"
[ -n "$sink" ] && pactl set-default-sink "$sink"
echo "Mic: ${src:-none}"
echo "Speaker: ${sink:-none}"
exit 0

#!/usr/bin/env bash
# Reconnect trusted Bluetooth earbuds/headsets and switch them to headset (microphone) mode,
# then make their mic the default input. Run at login before MannMitra starts
# (scripts/mannmitra.desktop does this). Safe to run when no Bluetooth headset is used.

for mac in $(bluetoothctl devices Trusted 2>/dev/null | awk '{print $2}'); do
    bluetoothctl connect "$mac" >/dev/null 2>&1
done
sleep 3

card=$(pactl list cards short 2>/dev/null | awk '/bluez_card/{print $2; exit}')
[ -n "$card" ] || exit 0

pactl set-card-profile "$card" headset-head-unit-msbc 2>/dev/null \
    || pactl set-card-profile "$card" headset-head-unit 2>/dev/null
sleep 1

src=$(pactl list sources short 2>/dev/null | awk '/bluez_input/{print $2; exit}')
[ -n "$src" ] && pactl set-default-source "$src"
sink=$(pactl list sinks short 2>/dev/null | awk '/bluez_output/{print $2; exit}')
[ -n "$sink" ] && pactl set-default-sink "$sink"
echo "Bluetooth mic: ${src:-none}"
exit 0

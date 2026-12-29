#!/usr/bin/env bash
# One-time setup on Raspberry Pi 4B (Raspberry Pi OS Bookworm 64-bit, with desktop).
# Run from the project folder:  bash scripts/setup_pi.sh
set -euo pipefail

echo "== System packages =="
sudo apt-get update
sudo apt-get install -y python3-venv python3-dev libportaudio2 libsndfile1 ffmpeg \
  libsdl2-2.0-0 libsdl2-mixer-2.0-0 libsdl2-ttf-2.0-0 python3-lgpio alsa-utils \
  pipewire pipewire-pulse pipewire-alsa wireplumber libspa-0.2-bluetooth pulseaudio-utils \
  build-essential fonts-dejavu-core

echo "== Enable SPI (for the ILI9341 TFT) =="
sudo raspi-config nonint do_spi 0 || true
# pipewire-alsa gives programs a "pipewire"/"default" audio device, so USB *and* Bluetooth
# microphones/speakers work; libspa-0.2-bluetooth adds Bluetooth headset (mic) support.

echo "== Permissions (GPS serial port, audio, GPIO) =="
sudo usermod -aG dialout,audio,gpio "$USER"

echo "== Virtual environment =="
# --system-site-packages lets gpiozero use the apt-installed lgpio driver.
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
# Without its dependencies: openwakeword would ask for tflite-runtime, which has no build for
# newer Python on the Pi. MannMitra uses onnxruntime (installed above) for the wake word.
.venv/bin/pip install --no-deps "openwakeword>=0.6"

echo "== Extra wake words (hello, hi, namaste) =="
bash scripts/get_wakewords.sh || echo "Skipped: run 'bash scripts/get_wakewords.sh' later"

echo "== Config =="
[ -f .env ] || cp .env.example .env
mkdir -p device/secrets device/data

echo "== Autostart on desktop login =="
mkdir -p "$HOME/.config/autostart"
cp scripts/mannmitra.desktop "$HOME/.config/autostart/"

cat <<'EOF'

Done. Next steps:
  1. Reboot once (so the new permissions apply):   sudo reboot
  2. Edit .env for the Pi:  TRIGGER_MODE=wakeword, DISPLAY_TYPE=ili9341, GPS_PORT=/dev/ttyACM0,
     LOCATION_SOURCE=auto, SIM_LAT/SIM_LNG empty, PANIC_BUTTON_PIN=17
  3. Test:   cd ~/MannMitra/device && ../.venv/bin/python -m mannmitra check
  4. Run:    cd ~/MannMitra/device && ../.venv/bin/python -m mannmitra run --mode wakeword
  MannMitra now also starts by itself after every boot (log: device/data/mannmitra.log).
  To turn autostart off:  rm ~/.config/autostart/mannmitra.desktop
EOF

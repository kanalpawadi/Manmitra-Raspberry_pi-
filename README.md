# MannMitra – AI & IoT Based Student Support System

A portable voice companion for college students, built on a Raspberry Pi 4B. It helps with studies, offers a friendly ear, estimates mood from the student's voice, shows expressions on a TFT screen, and alerts a trusted contact (with GPS location) through a web dashboard. It speaks **Marathi, Hindi and English**.

The software and services cost **₹0 a month**: Groq free tier, Firebase Spark plan, edge-tts, and OpenStreetMap.

```
┌──────────────── Raspberry Pi 4B (device/) ───────────────────┐
│ USB mic → wake word → record ─┬→ Groq Whisper (speech→text)  │
│                               └→ librosa voice cues          │
│        Groq LLM → {reply, language, emotion, expression, alert}
│        edge-tts → speaker     pygame face → HDMI TFT         │
│        USB GPS + panic button → alert                        │
└──────────────────────────────┬───────────────────────────────┘
                               ▼ internet
     Firebase (Realtime DB + Auth + Cloud Messaging + Hosting)
                               ▼
     Guardian dashboard (dashboard/): alerts, map, location request, mood
```

## Project layout

| Path | What it is |
|---|---|
| `device/mannmitra/assistant.py` | Main logic: conversation, alerts, location requests |
| `device/mannmitra/brain.py`, `prompts.py` | Groq LLM, system prompt, fixed phrases in en/hi/mr |
| `device/mannmitra/stt.py`, `audio_io.py`, `wakeword.py` | Whisper speech-to-text, recording, wake word |
| `device/mannmitra/emotion.py` | Voice emotion cues (pitch, energy, speaking rate) |
| `device/mannmitra/tts.py` | edge-tts voices (gTTS fallback) |
| `device/mannmitra/display.py` | Animated faces on the TFT screen |
| `device/mannmitra/cloud.py` | Firebase: alerts, offline retry queue, push notifications, location sharing |
| `device/mannmitra/gps.py`, `panic_button.py`, `telegram_alert.py` | GPS, GPIO button, optional Telegram backup alert |
| `dashboard/` | Guardian web app plus Firebase Hosting and security rules |
| `scripts/` | Raspberry Pi setup script and autostart service |

## 1. Run on your PC (development)

The virtual environment is in `.venv` and already has every dependency installed.

```powershell
.\.venv\Scripts\Activate.ps1
```
```powershell
Copy-Item .env.example .env
```
Open `.env` and set at least `GROQ_API_KEY` (free key from console.groq.com). Then, from the `device` folder:

```powershell
cd device
```
```powershell
python -m mannmitra check
```
```powershell
python -m mannmitra run --mode text --no-cloud
```

### Modes

| Mode | How it works |
|---|---|
| `--mode text` | Type your messages. No microphone needed. |
| `--mode keyboard` | Press Enter, then speak. |
| `--mode wakeword` | Say the wake word ("hey jarvis" by default). This is the mode the device uses. |

### Test commands

You can type these in any mode:

| Command | What it does |
|---|---|
| `!panic` | Same as holding the panic button |
| `!locreq` | Pretends the guardian pressed "Request location" |
| `!ack` | Pretends the guardian acknowledged an alert |
| `!reset` | Clears the conversation history |
| `!quit` | Exits |

### Run the offline tests

```powershell
python -m pytest
```

## 2. Firebase setup (free Spark plan)

1. Create a project at console.firebase.google.com. Do **not** upgrade to the Blaze plan.
2. **Build → Authentication** → turn on **Email/Password**.
3. **Build → Realtime Database** → create a database (locked mode). Copy its URL into `.env` as `FIREBASE_DB_URL`.
4. **Project settings → Service accounts → Generate new private key** → save it as `device/secrets/firebase-service-account.json`.
5. **Project settings → General → Add app → Web** → paste the config into `dashboard/public/firebase-config.js`.
6. **Project settings → Cloud Messaging → Web Push certificates → Generate key pair** → paste the key as `FIREBASE_VAPID_KEY` in the same file.
7. Deploy the dashboard and security rules (needs Node.js):
   ```powershell
   npm install -g firebase-tools
   ```
   ```powershell
   cd dashboard; firebase login; firebase use --add; firebase deploy
   ```
   Put the hosting URL into `.env` as `DASHBOARD_URL`.
8. The guardian opens the dashboard, creates an account and clicks **Enable notifications**.
9. Link the guardian to the device:
   ```powershell
   python -m mannmitra link-guardian guardian@example.com
   ```

Free-plan notes: Cloud Functions need the paid plan, so the **device itself sends push notifications** using the Admin SDK. Phone/SMS login and Google Maps also need billing, so the dashboard uses email login and OpenStreetMap.

## 3. Raspberry Pi 4B

**Hardware:** Raspberry Pi 4B, 2.4-2.8" ILI9341 SPI TFT (CS=GPIO5, DC=GPIO24, RESET=GPIO25), USB microphone, speaker (3.5 mm jack with amplifier, or USB), USB GPS (for example a u-blox USB dongle), push button on GPIO17 and GND, UPS HAT or 5V/3A power bank, heatsink and fan.

Use Raspberry Pi OS (64-bit) **with desktop** (these examples use user `b`). On the Pi:

```bash
git clone https://github.com/kanalpawadi/Manmitra-Raspberry_pi-.git ~/MannMitra
cd ~/MannMitra
bash scripts/setup_pi.sh
```

**Secrets are not in git.** Copy these two files from your laptop to the Pi:

```powershell
scp D:\PROJECTS\MannMitra\.env b@raspberrypi.local:~/MannMitra/.env
```
```powershell
scp D:\PROJECTS\MannMitra\device\secrets\firebase-service-account.json b@raspberrypi.local:~/MannMitra/device/secrets/
```

Then edit `~/MannMitra/.env` on the Pi:
- `TRIGGER_MODE=wakeword`
- `DISPLAY_TYPE=ili9341` (small SPI TFT), or `DISPLAY_TYPE=window` with `DISPLAY_FULLSCREEN=true` for HDMI
- `GPS_PORT=/dev/ttyACM0` (or `/dev/ttyUSB0`)
- `PANIC_BUTTON_PIN=17`
- empty `SIM_LAT` and `SIM_LNG`

Reboot (`sudo reboot`), then test with `cd ~/MannMitra/device && ../.venv/bin/python -m mannmitra check`. The setup script installs desktop autostart (`scripts/mannmitra.desktop`), so MannMitra starts full-screen after every boot and logs to `device/data/mannmitra.log`. `scripts/mannmitra.service` is an alternative for running without a desktop.

To get later code changes on the Pi: `cd ~/MannMitra && git pull`, then reboot.

## Safety and privacy

- **Wake words are detected locally.** Say "Hey Jarvis", or "hello", "hi", "hey", "namaste" or "namaskar" on its own, then pause. The greetings need a one-time download: `bash scripts/get_wakewords.sh`.
- **Emergency phrases are detected locally.** Phrases such as "help help", "emergency", "save me", "बचाओ" and "वाचवा" raise an alert immediately, without waiting for the AI.
- **Holding the panic button for 1 second** sends an alert.
- **Crisis replies** share Tele-MANAS **14416** and the counsellor's number, then *ask* before informing the trusted contact.
- **Location sharing needs the student's consent.** When the guardian requests it, the device asks out loud. An unclear answer counts as "no".
- **Nothing the student says is stored.** Only alerts and an optional mood label (`LOG_MOODS`) go to Firebase. No audio is saved.
- **Email alerts (optional, free):** run `python -m mannmitra setup-email` to also email the trusted contact through Gmail. The email has the reason, mood, time and location.
- **Location without a GPS module:** the student's phone can share its GPS. Create an account at `/share.html` on the dashboard site, run `python -m mannmitra link-student EMAIL` on the Pi, then tap *Share my location*. Only the device can read it; the trusted contact sees it through an alert or with the student's consent.
- **Alerts survive internet drops.** They are queued in `device/data/pending_alerts.json` and retried every 15 s.
- **Known limitation:** the Firebase service-account key is stored on the device so it can send push notifications on the free plan. Keep the device and the key private.

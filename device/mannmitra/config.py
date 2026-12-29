"""Central configuration, loaded from the project's .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# device/mannmitra/config.py -> project root is two levels above the package
PACKAGE_DIR = Path(__file__).resolve().parent
DEVICE_DIR = PACKAGE_DIR.parent
ROOT_DIR = DEVICE_DIR.parent

load_dotenv(ROOT_DIR / ".env")


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _float(name: str, default: float | None) -> float | None:
    value = os.getenv(name, "").strip()
    if value == "":
        return default
    return float(value)


def _int(name: str, default: int | None) -> int | None:
    value = os.getenv(name, "").strip()
    if value == "":
        return default
    return int(value)


def _device(name: str):
    """Audio device: empty -> system default, number -> index, text -> name match."""
    value = os.getenv(name, "").strip()
    if value == "":
        return None
    return int(value) if value.isdigit() else value


@dataclass
class Config:
    # --- Student / device ---
    student_name: str
    device_id: str
    default_language: str          # en | hi | mr
    counsellor_phone: str

    # --- Groq ---
    groq_api_key: str
    llm_model: str
    stt_model: str
    llm_backups: list[str]         # used when the main model reaches its free limit
    stt_backups: list[str]

    # --- Interaction ---
    trigger_mode: str              # wakeword | keyboard | text
    wakeword_model: str
    wakeword_threshold: float
    wake_greetings: str            # extra wake words, comma separated; empty = off

    # --- Audio ---
    mic_device: object
    sample_rate: int
    silence_threshold: float
    silence_seconds: float
    max_record_seconds: float
    no_speech_timeout: float
    continuous_chat: bool          # keep listening after each reply, without the wake word
    follow_up_seconds: float       # how long to wait for the next sentence before going idle

    # --- Voice output ---
    tts_engine: str                # edge | gtts
    voice_en: str
    voice_hi: str
    voice_mr: str

    # --- Display ---
    display_enabled: bool
    fullscreen: bool
    display_width: int
    display_height: int
    display_type: str              # window (HDMI/desktop) | ili9341 (small SPI TFT)
    tft_cs_pin: int
    tft_dc_pin: int
    tft_rst_pin: int
    tft_rotation: int
    tft_baudrate: int

    # --- Firebase ---
    firebase_enabled: bool
    firebase_credentials: Path
    firebase_db_url: str
    dashboard_url: str
    log_moods: bool

    # --- GPS ---
    gps_port: str
    gps_baud: int
    location_source: str           # auto | windows | simulated
    sim_lat: float | None
    sim_lng: float | None

    # --- Panic button ---
    panic_button_pin: int | None

    # --- Email alert (Gmail) ---
    alert_email_from: str
    alert_email_app_password: str
    alert_email_to: str            # one or more addresses, separated by commas

    # --- Telegram backup alert ---
    telegram_bot_token: str
    telegram_chat_id: str

    # --- Paths ---
    data_dir: Path

    @property
    def voices(self) -> dict[str, str]:
        return {"en": self.voice_en, "hi": self.voice_hi, "mr": self.voice_mr}


def load() -> Config:
    creds = _str("FIREBASE_CREDENTIALS", "device/secrets/firebase-service-account.json")
    creds_path = Path(creds)
    if not creds_path.is_absolute():
        creds_path = ROOT_DIR / creds_path

    data_dir = DEVICE_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    return Config(
        student_name=_str("STUDENT_NAME", "Student"),
        device_id=_str("DEVICE_ID", "mannmitra-001"),
        default_language=_str("DEFAULT_LANGUAGE", "en"),
        counsellor_phone=_str("COUNSELLOR_PHONE", ""),
        groq_api_key=_str("GROQ_API_KEY"),
        llm_model=_str("GROQ_LLM_MODEL", "openai/gpt-oss-120b"),
        stt_model=_str("GROQ_STT_MODEL", "whisper-large-v3"),
        llm_backups=_list("GROQ_LLM_BACKUPS", "qwen/qwen3.8-27b,openai/gpt-oss-20b"),
        stt_backups=_list("GROQ_STT_BACKUPS", "whisper-large-v3-turbo"),
        trigger_mode=_str("TRIGGER_MODE", "keyboard").lower(),
        wakeword_model=_str("WAKEWORD_MODEL", "hey_jarvis"),
        wakeword_threshold=_float("WAKEWORD_THRESHOLD", 0.5),
        wake_greetings=os.getenv("WAKE_GREETINGS", "hello,hi,hey,namaste,namaskar").strip(),
        mic_device=_device("MIC_DEVICE"),
        sample_rate=16000,
        silence_threshold=_float("SILENCE_THRESHOLD", 0.015),
        silence_seconds=_float("SILENCE_SECONDS", 0.8),
        max_record_seconds=_float("MAX_RECORD_SECONDS", 15.0),
        no_speech_timeout=_float("NO_SPEECH_TIMEOUT", 6.0),
        continuous_chat=_bool("CONTINUOUS_CHAT", True),
        follow_up_seconds=_float("FOLLOW_UP_SECONDS", 8.0),
        tts_engine=_str("TTS_ENGINE", "edge").lower(),
        voice_en=_str("VOICE_EN", "en-IN-NeerjaNeural"),
        voice_hi=_str("VOICE_HI", "hi-IN-SwaraNeural"),
        voice_mr=_str("VOICE_MR", "mr-IN-AarohiNeural"),
        display_enabled=_bool("DISPLAY_ENABLED", True),
        fullscreen=_bool("DISPLAY_FULLSCREEN", False),
        display_width=_int("DISPLAY_WIDTH", 480),
        display_height=_int("DISPLAY_HEIGHT", 320),
        display_type=_str("DISPLAY_TYPE", "window").lower(),
        tft_cs_pin=_int("TFT_CS_PIN", 5),
        tft_dc_pin=_int("TFT_DC_PIN", 24),
        tft_rst_pin=_int("TFT_RST_PIN", 25),
        tft_rotation=_int("TFT_ROTATION", 90),
        tft_baudrate=_int("TFT_BAUDRATE", 24000000),
        firebase_enabled=_bool("FIREBASE_ENABLED", True),
        firebase_credentials=creds_path,
        firebase_db_url=_str("FIREBASE_DB_URL"),
        dashboard_url=_str("DASHBOARD_URL"),
        log_moods=_bool("LOG_MOODS", True),
        gps_port=_str("GPS_PORT"),
        gps_baud=_int("GPS_BAUD", 9600),
        location_source=_str("LOCATION_SOURCE", "auto").lower(),
        sim_lat=_float("SIM_LAT", None),
        sim_lng=_float("SIM_LNG", None),
        panic_button_pin=_int("PANIC_BUTTON_PIN", None),
        alert_email_from=_str("ALERT_EMAIL_FROM"),
        alert_email_app_password=_str("ALERT_EMAIL_APP_PASSWORD"),
        alert_email_to=_str("ALERT_EMAIL_TO"),
        telegram_bot_token=_str("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_str("TELEGRAM_CHAT_ID"),
        data_dir=data_dir,
    )

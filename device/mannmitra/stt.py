"""Speech-to-text with Whisper hosted on Groq."""
from __future__ import annotations

import json
import logging
import re

import numpy as np

from .audio_io import to_wav_bytes
from .model_chain import ModelChain

log = logging.getLogger(__name__)

_LANG_CODES = {"english": "en", "hindi": "hi", "marathi": "mr", "en": "en", "hi": "hi", "mr": "mr"}

# Whisper sometimes "hears" these on silence or noise.
_HALLUCINATIONS = {"", "thank you.", "thanks for watching!", "you", ".", "bye."}


# Common Marathi words that are not Hindi: Whisper often labels Marathi as Hindi.
_MARATHI = re.compile(r"(?<![\u0900-\u097F])(आहे|आहेत|मला|तुला|काय|नाही|मी|होतं|होते|झालं|पाहिजे|सांग|कसं|कसा)(?![\u0900-\u097F])")


class SpeechToText:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.models = ModelChain([cfg.stt_model, *cfg.stt_backups])

    def transcribe(self, audio: np.ndarray) -> tuple[str, str | None]:
        """Returns (text, language_code or None). Falls back to offline recognition (English only)."""
        try:
            return self._online(audio)
        except Exception as exc:
            text = self._offline(audio)
            if text is None:
                raise
            log.warning("Online speech recognition not available (%s), used the offline one", exc)
            log.info("Heard offline: %s", text)
            return text, None

    def _offline(self, audio: np.ndarray) -> str | None:
        """Less accurate, but emergency phrases still work without internet or free requests left."""
        try:
            from .greetings import load_model

            model = load_model(str(self.cfg.data_dir))
            if model is None:
                return None
            import vosk

            rec = vosk.KaldiRecognizer(model, self.cfg.sample_rate)
            rec.AcceptWaveform((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
            return json.loads(rec.FinalResult()).get("text", "").strip()
        except Exception as exc:
            log.warning("Offline speech recognition failed: %s", exc)
            return None

    def _online(self, audio: np.ndarray) -> tuple[str, str | None]:
        wav = to_wav_bytes(audio, self.cfg.sample_rate)
        result = self.models.call(lambda model: self.client.audio.transcriptions.create(
            file=("speech.wav", wav),
            model=model,
            response_format="verbose_json",
            temperature=0.0,
            prompt="The speaker is a college student in India speaking Marathi, Hindi or English.",
        ))
        text = (getattr(result, "text", "") or "").strip()
        language = getattr(result, "language", None)
        if language is None and hasattr(result, "model_dump"):
            language = result.model_dump().get("language")
        lang = _LANG_CODES.get(str(language or "").lower())

        if text.lower() in _HALLUCINATIONS:
            return "", lang
        # On noise Whisper sometimes invents text in other languages (often Japanese/Korean/Chinese).
        # MannMitra only supports English, Hindi and Marathi: drop text with no Latin or Devanagari letters.
        if lang is None and not re.search(r"[A-Za-z\u0900-\u097F]", text):
            log.info("Ignored unsupported-language transcript (%s): %s", language, text)
            return "", None
        # Hindi/Marathi speech is written in Devanagari. If the text is in Latin letters, the language
        # guess is unreliable ("How much is it?" as Marathi), so let the AI decide from the words.
        if lang in ("hi", "mr") and not re.search(r"[\u0900-\u097F]", text):
            lang = None
        if lang == "hi" and _MARATHI.search(text):
            lang = "mr"
        log.info("Heard (%s): %s", lang or "?", text)
        return text, lang

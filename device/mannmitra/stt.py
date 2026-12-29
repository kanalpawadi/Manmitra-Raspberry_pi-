"""Speech-to-text with Whisper hosted on Groq."""
from __future__ import annotations

import logging
import re

import numpy as np

from .audio_io import to_wav_bytes

log = logging.getLogger(__name__)

_LANG_CODES = {"english": "en", "hindi": "hi", "marathi": "mr", "en": "en", "hi": "hi", "mr": "mr"}

# Whisper sometimes "hears" these on silence or noise.
_HALLUCINATIONS = {"", "thank you.", "thanks for watching!", "you", ".", "bye."}


class SpeechToText:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client

    def transcribe(self, audio: np.ndarray) -> tuple[str, str | None]:
        """Returns (text, language_code or None)."""
        wav = to_wav_bytes(audio, self.cfg.sample_rate)
        result = self.client.audio.transcriptions.create(
            file=("speech.wav", wav),
            model=self.cfg.stt_model,
            response_format="verbose_json",
            temperature=0.0,
            prompt="The speaker is a college student in India speaking Marathi, Hindi or English.",
        )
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
        log.info("Heard (%s): %s", lang or "?", text)
        return text, lang

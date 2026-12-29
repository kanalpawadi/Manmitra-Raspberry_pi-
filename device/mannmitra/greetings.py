"""Extra wake words ("hello", "hi", "namaste", ...) found offline with a small Vosk model.

Greetings are common words, so one only counts when it is said on its own: a short burst of
speech with quiet before and after it. "Hello" wakes MannMitra; "he said hello to me" does not.
"""
from __future__ import annotations

import collections
import functools
import json
import logging
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

MODEL_NAME = "vosk-model-small-en-in-0.4"

# How the recogniser may write each greeting. Some are not in its dictionary, or sound the same as another
# word, so they are listed by sound (measured with Indian English, Hindi and Marathi voices).
_NAMASTE = ["namaste", "nah must", "nah must say", "nah must cut", "nah must guard", "nah must scar", "name a scar"]
SOUNDS_LIKE = {
    "hello": ["hello", "halo", "fellow"],
    "hi": ["hi", "high", "h i", "hi i"],
    "namaste": _NAMASTE,
    "namaskar": _NAMASTE,
}
# Everyday words that sound similar. Without them, any short sound would be forced into a greeting.
DECOYS = ("my yes no nah okay and what how why who yellow help bye five nine come go now one two you me we name man "
          "thank good right all guard scar must").split()


@functools.lru_cache(maxsize=1)
def load_model(data_dir: str):
    """The offline speech model, shared by the wake words and the backup speech recognition. None if missing."""
    path = Path(data_dir) / MODEL_NAME
    if not (path / "graph").exists():
        return None
    import vosk

    vosk.SetLogLevel(-2)
    return vosk.Model(str(path))


class GreetingDetector:
    RATE = 16000
    MIN_SECONDS, MAX_SECONDS = 0.1, 1.5
    QUIET_BEFORE, QUIET_AFTER = 0.3, 0.4
    BLOCK = 320  # 20 ms

    def __init__(self, model, greetings: list[str]):
        import vosk

        self._vosk = vosk
        self.model = model
        self.names = greetings
        self.phrases: dict[str, str] = {}
        for greeting in greetings:
            for sound in SOUNDS_LIKE.get(greeting, [greeting]):
                for ending in ("", " mitra"):
                    self.phrases[sound + ending] = greeting
        self.grammar = json.dumps(list(self.phrases) + sorted(set(DECOYS)) + ["[unk]"])
        self.reset()

    def reset(self) -> None:
        self._rest = np.zeros(0, dtype=np.int16)
        self._levels = collections.deque(maxlen=250)              # last 5 s, to follow the room noise
        self._before = collections.deque(maxlen=int(0.3 * self.RATE / self.BLOCK))
        self._speech: list[np.ndarray] = []
        self._quiet = 10.0                                        # seconds of quiet before the current block
        self._quiet_before_speech = 0.0
        self._loud = 0.0

    def feed(self, pcm: np.ndarray) -> str | None:
        """Add 16 kHz int16 audio; returns the greeting when one was just said on its own."""
        self._rest = np.concatenate([self._rest, pcm])
        found = None
        while len(self._rest) >= self.BLOCK:
            block, self._rest = self._rest[:self.BLOCK], self._rest[self.BLOCK:]
            found = self._block(block) or found
        return found

    def _block(self, block: np.ndarray) -> str | None:
        seconds = self.BLOCK / self.RATE
        level = float(np.sqrt(np.mean((block / 32768.0) ** 2)))
        self._levels.append(level)
        noise = float(np.percentile(self._levels, 20))
        if level > max(0.006, noise * 2.2):
            if not self._speech:
                self._quiet_before_speech = self._quiet
                self._speech = list(self._before)
                self._loud = 0.0
            self._loud += seconds + (self._quiet if self._loud else 0.0)  # length, including short gaps
            self._quiet = 0.0
            self._speech.append(block)
            return None

        self._quiet += seconds
        self._before.append(block)
        if not self._speech:
            return None
        if self._loud <= self.MAX_SECONDS:
            self._speech.append(block)
        if self._quiet < self.QUIET_AFTER:
            return None
        speech, self._speech = self._speech, []
        if self.MIN_SECONDS <= self._loud <= self.MAX_SECONDS and self._quiet_before_speech >= self.QUIET_BEFORE:
            return self.recognise(np.concatenate(speech))
        return None

    def recognise(self, pcm: np.ndarray) -> str | None:
        rec = self._vosk.KaldiRecognizer(self.model, self.RATE, self.grammar)
        rec.AcceptWaveform(pcm.astype("<i2").tobytes())
        text = json.loads(rec.FinalResult()).get("text", "")
        text = text.replace("[unk]", "").strip()
        greeting = self.phrases.get(text)
        log.debug("Short speech: %r -> %s", text, greeting)
        return greeting


def load_detector(cfg) -> GreetingDetector | None:
    """The detector, or None (with a clear message) when it is switched off or not installed."""
    words = [w.strip().lower() for w in cfg.wake_greetings.split(",") if w.strip()]
    if not words:
        return None
    if not (Path(cfg.data_dir) / MODEL_NAME / "graph").exists():
        log.warning("Wake words %s need a one-time download: bash scripts/get_wakewords.sh", ", ".join(words))
        return None
    try:
        return GreetingDetector(load_model(str(cfg.data_dir)), words)
    except Exception as exc:
        log.warning("Greeting wake words not available: %s", exc)
        return None

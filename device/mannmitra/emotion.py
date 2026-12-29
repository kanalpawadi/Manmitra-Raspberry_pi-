"""Voice-based emotion cues from pitch, loudness and speaking rate (librosa).

Absolute values depend heavily on the microphone, so each utterance is compared with
this student's own running baseline. The result is a short hint for the AI, which
combines it with the meaning of the words.
"""
from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger(__name__)


def extract_features(audio: np.ndarray, sample_rate: int) -> dict | None:
    import librosa

    if audio is None or len(audio) < sample_rate * 0.5:
        return None
    audio = audio.astype(np.float32)

    rms = librosa.feature.rms(y=audio)[0]
    voiced = rms > max(np.median(rms), 1e-4)

    f0 = librosa.yin(audio, fmin=70, fmax=400, sr=sample_rate)
    n = min(len(f0), len(voiced))
    f0_voiced = f0[:n][voiced[:n]]
    if len(f0_voiced) < 3:
        f0_voiced = f0

    duration = len(audio) / sample_rate
    onsets = librosa.onset.onset_detect(y=audio, sr=sample_rate)

    return {
        "energy": float(np.mean(rms)),
        "pitch_mean": float(np.mean(f0_voiced)),
        "pitch_std": float(np.std(f0_voiced)),
        "rate": float(len(onsets) / duration),
    }


class VoiceEmotionAnalyzer:
    ALPHA = 0.3  # how quickly the personal baseline adapts

    def __init__(self, sample_rate: int):
        self.sample_rate = sample_rate
        self.baseline: dict | None = None

    def warm_up(self) -> None:
        """librosa compiles code on first use (several seconds on a Pi): do it before the first question."""
        try:
            extract_features(np.random.default_rng(0).normal(0, 0.05, self.sample_rate), self.sample_rate)
        except Exception as exc:
            log.debug("Warm-up failed: %s", exc)

    def analyze(self, audio: np.ndarray) -> dict | None:
        try:
            feats = extract_features(audio, self.sample_rate)
        except Exception as exc:
            log.warning("Voice analysis failed: %s", exc)
            return None
        if feats is None:
            return None

        if self.baseline is None:
            self.baseline = dict(feats)
            arousal = "normal"
            ratios = {k: 1.0 for k in feats}
        else:
            ratios = {k: feats[k] / max(self.baseline[k], 1e-6) for k in feats}
            score = 0
            score += 1 if ratios["energy"] > 1.5 else -1 if ratios["energy"] < 0.6 else 0
            score += 1 if ratios["pitch_mean"] > 1.15 else -1 if ratios["pitch_mean"] < 0.88 else 0
            score += 1 if ratios["pitch_std"] > 1.4 else 0
            score += 1 if ratios["rate"] > 1.3 else -1 if ratios["rate"] < 0.7 else 0
            arousal = "high" if score >= 2 else "low" if score <= -2 else "normal"
            for k in feats:
                self.baseline[k] = (1 - self.ALPHA) * self.baseline[k] + self.ALPHA * feats[k]

        hint = {
            "high": "louder/faster/higher-pitched than usual (possibly excited, angry or stressed)",
            "low": "quieter/slower/lower than usual (possibly sad or tired)",
            "normal": "tone close to the student's usual",
        }[arousal]
        result = {**feats, "arousal": arousal, "hint": hint}
        log.info("Voice cues: %s (energy x%.2f, pitch x%.2f, rate x%.2f)", arousal,
                 ratios["energy"], ratios["pitch_mean"], ratios["rate"])
        return result

"""Microphone recording with simple silence detection."""
from __future__ import annotations

import collections
import io
import logging

import numpy as np
import sounddevice as sd
import soundfile as sf

log = logging.getLogger(__name__)


def to_wav_bytes(audio: np.ndarray, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, audio, sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


class Recorder:
    """Records one spoken sentence: starts on voice, stops after a pause."""

    BLOCK_SECONDS = 0.03
    PRE_ROLL_SECONDS = 0.3
    MAX_THRESHOLD = 0.05  # a noisy start must never make normal speech count as silence

    def __init__(self, cfg):
        self.cfg = cfg
        self.sample_rate = cfg.sample_rate
        self.threshold = cfg.silence_threshold

    def calibrate(self, seconds: float = 1.0) -> None:
        """Measure room noise once so the voice threshold sits above it."""
        try:
            audio = sd.rec(int(seconds * self.sample_rate), samplerate=self.sample_rate,
                           channels=1, dtype="float32", device=self.cfg.mic_device)
            sd.wait()
            # Median of short blocks: one click or word during calibration does not count as noise.
            block = int(self.sample_rate * self.BLOCK_SECONDS)
            mono = audio[:len(audio) // block * block, 0].reshape(-1, block)
            noise = float(np.median(np.sqrt(np.mean(mono ** 2, axis=1))))
            self.threshold = max(self.cfg.silence_threshold, min(noise * 3.0, self.MAX_THRESHOLD))
            log.info("Mic noise %.4f -> voice threshold %.4f", noise, self.threshold)
        except Exception as exc:  # no mic in text mode, etc.
            log.warning("Mic calibration skipped: %s", exc)

    def record_utterance(self, wait_seconds: float | None = None, quiet: bool = False) -> np.ndarray | None:
        """wait_seconds: how long to wait for speech to start. quiet: hearing nothing is normal (no warning)."""
        wait_seconds = wait_seconds or self.cfg.no_speech_timeout
        sr = self.sample_rate
        block = int(sr * self.BLOCK_SECONDS)
        pre_roll = collections.deque(maxlen=int(self.PRE_ROLL_SECONDS / self.BLOCK_SECONDS))
        frames: list[np.ndarray] = []
        started = False
        silent = 0.0
        elapsed = 0.0
        peak = 0.0

        with sd.InputStream(samplerate=sr, channels=1, dtype="float32",
                            blocksize=block, device=self.cfg.mic_device) as stream:
            while True:
                data, _ = stream.read(block)
                mono = data[:, 0].copy()
                elapsed += self.BLOCK_SECONDS
                level = float(np.sqrt(np.mean(mono ** 2)))
                peak = max(peak, level)
                # Once speaking, the pause is judged against the speaker's own loudness too, so steady
                # background noise does not keep the recording open.
                loud = level > (max(self.threshold, peak * 0.12) if started else self.threshold)

                if started:
                    frames.append(mono)
                    silent = 0.0 if loud else silent + self.BLOCK_SECONDS
                    if silent >= self.cfg.silence_seconds:
                        break
                elif loud:
                    started = True
                    frames.extend(pre_roll)
                    frames.append(mono)
                else:
                    pre_roll.append(mono)
                    if elapsed >= wait_seconds:
                        if quiet:
                            return None
                        log.warning("No speech heard: loudest level %.4f, needed %.4f. If you did speak, check the "
                                    "microphone or lower SILENCE_THRESHOLD in .env", peak, self.threshold)
                        return None

                if elapsed >= self.cfg.max_record_seconds:
                    break

        audio = np.concatenate(frames) if frames else None
        if audio is None or len(audio) < sr * 0.4:  # under 0.4 s is almost certainly noise
            return None
        return audio


def list_microphones() -> str:
    return str(sd.query_devices())

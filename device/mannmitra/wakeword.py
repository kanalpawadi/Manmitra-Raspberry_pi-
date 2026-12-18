"""Wake-word detection with openWakeWord (runs locally on the Pi)."""
from __future__ import annotations

import logging
from typing import Callable

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

FRAME = 1280  # 80 ms at 16 kHz, what openWakeWord expects


class WakeWordListener:
    def __init__(self, cfg):
        import openwakeword
        from openwakeword.model import Model

        self.cfg = cfg
        # Downloads the shared feature models + the chosen wake-word model on first run.
        openwakeword.utils.download_models(model_names=[cfg.wakeword_model])
        self.model = Model(wakeword_models=[cfg.wakeword_model], inference_framework="onnx")
        log.info("Wake word ready: say '%s'", cfg.wakeword_model.replace("_", " "))

    def wait(self, should_stop: Callable[[], bool]) -> bool:
        """Block until the wake word is heard (True) or should_stop() becomes true (False)."""
        self.model.reset()
        with sd.InputStream(samplerate=16000, channels=1, dtype="int16",
                            blocksize=FRAME, device=self.cfg.mic_device) as stream:
            while not should_stop():
                data, _ = stream.read(FRAME)
                scores = self.model.predict(np.asarray(data[:, 0], dtype=np.int16))
                if scores and max(scores.values()) >= self.cfg.wakeword_threshold:
                    log.info("Wake word detected (%.2f)", max(scores.values()))
                    return True
        return False

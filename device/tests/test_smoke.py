"""Offline tests: no API keys, microphone or network needed.  Run:  cd device && python -m pytest"""
import os

import numpy as np
import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from mannmitra import config
from mannmitra.brain import parse_reply
from mannmitra.display import EXPRESSIONS, FaceDisplay
from mannmitra.emotion import VoiceEmotionAnalyzer
from mannmitra.prompts import PHRASES, build_system_prompt, phrase
from mannmitra.safety import is_emergency, parse_yes_no


@pytest.mark.parametrize("text", [
    "MannMitra help!", "This is an emergency", "please save me", "I'm in danger",
    "call my guardian", "मुझे बचाओ", "मला वाचवा", "bachao",
])
def test_emergency_detected(text):
    assert is_emergency(text)


@pytest.mark.parametrize("text", [
    "help me with calculus", "can you help me understand recursion", "I feel sad today",
    "मला गणित समजावून सांग", "मुझे फिजिक्स में मदद चाहिए",
])
def test_normal_requests_are_not_emergencies(text):
    assert not is_emergency(text)


@pytest.mark.parametrize("text,expected", [
    ("yes", True), ("Yes please share it", True), ("हाँ", True), ("हो, पाठवा", True), ("ok", True),
    ("no", False), ("नहीं", False), ("नाही", False), ("nako", False), ("no, don't", False),
    ("what is photosynthesis", None),
])
def test_yes_no(text, expected):
    assert parse_yes_no(text) is expected


def test_parse_reply_valid():
    r = parse_reply('{"reply":"नमस्कार","language":"mr","emotion":"happy","expression":"happy",'
                    '"intent":"chat","alert":false}', "en")
    assert r == {"reply": "नमस्कार", "language": "mr", "emotion": "happy",
                 "expression": "happy", "intent": "chat", "alert": False}


def test_parse_reply_repairs_bad_output():
    r = parse_reply("not json at all", "hi")
    assert r["reply"] == "not json at all" and r["language"] == "hi" and r["alert"] is False
    r = parse_reply('{"reply":"x","emotion":"crisis","expression":"weird","alert":"yes"}', "en")
    assert r["intent"] == "crisis" and r["expression"] == "caring" and r["alert"] is False


def test_phrases_have_all_languages():
    for key, table in PHRASES.items():
        assert set(table) == {"en", "hi", "mr"}, key
    assert "Aarav" in phrase("greeting", "mr", name="Aarav")


def test_system_prompt_mentions_helpline():
    p = build_system_prompt("Aarav", "9800000000")
    assert "14416" in p and "9800000000" in p and "Aarav" in p


def test_voice_emotion_baseline():
    sr = 16000
    t = np.linspace(0, 2, 2 * sr, endpoint=False)
    calm = (0.05 * np.sin(2 * np.pi * 150 * t)).astype(np.float32)
    loud = (0.4 * np.sin(2 * np.pi * 260 * t) * (1 + 0.5 * np.sin(2 * np.pi * 6 * t))).astype(np.float32)
    analyzer = VoiceEmotionAnalyzer(sr)
    assert analyzer.analyze(calm)["arousal"] == "normal"   # first utterance sets the baseline
    assert analyzer.analyze(loud)["arousal"] == "high"


def test_every_face_draws():
    import pygame

    pygame.display.init()
    pygame.font.init()
    screen = pygame.Surface((480, 320))
    font = pygame.font.Font(None, 24)
    face = FaceDisplay(config.load())
    for expr in EXPRESSIONS:
        for talking in (False, True):
            face.set(expression=expr, caption=expr, talking=talking, online=True)
            face.draw(screen, font, now=1000.0)
    pygame.quit()


def test_spi_tft_frames(tmp_path):
    """The ILI9341 path renders full-size PIL frames for every face, without real hardware."""
    import threading

    from mannmitra.display import SPIFaceDisplay

    class FakeTFT:
        def __init__(self):
            self.frames = []

        def image(self, img):
            self.frames.append(img)

        def fill(self, color):
            pass

    cfg = config.load()
    cfg.tft_rotation = 90
    tft = FakeTFT()
    face = SPIFaceDisplay(cfg, tft=tft)
    stop = threading.Event()
    face.set(expression="happy", caption="Hello", online=True)
    threading.Timer(0.4, stop.set).start()
    face.run(stop)
    assert tft.frames, "no frames sent to the TFT"
    assert tft.frames[0].size == (320, 240) and tft.frames[0].mode == "RGB"
    tft.frames[-1].save(tmp_path / "tft_frame.png")


def test_missing_tft_does_not_stop_the_app(monkeypatch):
    import threading

    from mannmitra.display import SPIFaceDisplay

    face = SPIFaceDisplay(config.load())

    def broken():
        raise OSError("no SPI")

    monkeypatch.setattr(face, "_open_tft", broken)
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    face.run(stop)  # must wait for stop, not raise
    assert stop.is_set()


@pytest.mark.parametrize("kind", ["click", "loud"])
def test_noisy_calibration_still_hears_speech(monkeypatch, kind):
    import numpy as np

    from mannmitra import audio_io

    def fake_rec(n, **_):
        audio = np.full((n, 1), 0.001 if kind == "click" else 0.3, dtype="float32")
        audio[:800] = 0.9
        return audio

    monkeypatch.setattr(audio_io.sd, "rec", fake_rec)
    monkeypatch.setattr(audio_io.sd, "wait", lambda: None)
    cfg = config.load()
    rec = audio_io.Recorder(cfg)
    rec.calibrate()
    assert rec.threshold == (cfg.silence_threshold if kind == "click" else rec.MAX_THRESHOLD)


def test_finds_only_other_companion_processes(tmp_path):
    from mannmitra.single_instance import find_others

    py = "/home/pi/MannMitra/.venv/bin/python"
    for pid, argv in {
        900001: [py, "-m", "mannmitra"],
        900002: [py, "-m", "mannmitra", "run", "--mode", "wakeword"],
        900003: [py, "-m", "mannmitra", "check"],
        900004: ["bash", "-c", f"sleep 8; {py} -m mannmitra run"],  # the autostart shell itself
        900005: ["python3", "tft_animation.py"],
        os.getpid(): [py, "-m", "mannmitra"],
    }.items():
        (tmp_path / str(pid)).mkdir()
        (tmp_path / str(pid) / "cmdline").write_bytes("\0".join(argv).encode() + b"\0")
    (tmp_path / "self").mkdir()
    assert sorted(find_others(tmp_path)) == [900001, 900002]


def test_cloud_disabled_is_safe(tmp_path):
    from mannmitra.cloud import Cloud

    cfg = config.load()
    cfg.firebase_enabled = False
    cfg.data_dir = tmp_path
    events = []
    cloud = Cloud(cfg, on_event=lambda *e: events.append(e))
    cloud.start()
    assert cloud.send_alert("button", "test", "neutral", None) is False
    cloud.stop()

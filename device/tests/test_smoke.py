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


def test_split_for_speech_keeps_every_word():
    from mannmitra.tts import split_for_speech

    long_first = ("Newton's first law says an object at rest stays at rest, and an object in motion keeps moving "
                  "unless a force acts on it. Think of a ball. It stops because of friction.")
    no_comma = ("The first law says that an object will stay still or keep moving in a straight line at the same "
                "speed unless a force acts on it.")
    for text in (long_first, no_comma, "Sure! Let's start.", "ठीक आहे। आपण अभ्यास करूया। तयार आहात का?", "Hello"):
        parts = split_for_speech(text)
        assert " ".join(parts) == text
        assert len(parts[0]) <= 80
    assert split_for_speech("  ") == []


def _voice_app(turns, continuous=True):
    """A MannMitra with fake mic, speech recognition, AI and speaker; returns it and a call log."""
    import queue
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from mannmitra.assistant import MannMitra
    from mannmitra.display import NullDisplay

    calls = []
    turns = iter(turns)
    app = MannMitra.__new__(MannMitra)
    app.cfg = config.load()
    app.cfg.continuous_chat = continuous
    app.display, app.events, app.lang = NullDisplay(), queue.Queue(), "en"
    app.pending, app.voice_mode, app.last_emotion, app.busy = None, True, "neutral", False
    app._chat_over, app._noise_turns, app._heard_at, app._face_gen = False, 0, None, 0
    app._pool = ThreadPoolExecutor(1)

    def record(wait_seconds=None, quiet=False):
        calls.append("quiet" if quiet else "listen")
        app.turn = next(turns)
        return None if app.turn is None else np.zeros(16000, dtype="float32")

    app.recorder = SimpleNamespace(record_utterance=record)
    app.stt = SimpleNamespace(transcribe=lambda audio: (app.turn, "en"))
    app.emotion = SimpleNamespace(analyze=lambda audio: None)
    app.brain = SimpleNamespace(
        respond=lambda text, *_: parse_reply(
            '{"reply": "ok", "intent": "%s"}' % ("goodbye" if "bye" in text else
                                                    "crisis" if "die" in text else "chat"), "en"),
        reset=lambda: None)
    app.cloud = SimpleNamespace(log_mood=lambda emotion: None)

    def say(text, lang, on_start=None, on_end=None, cache=False):
        on_start()
        on_end()
        calls.append("say")

    app.speaker = SimpleNamespace(say=say)
    return app, calls


def _drain(app, limit=20):
    app.events.put(("wake",))
    for _ in range(limit):
        if app.events.empty():
            return
        app.handle(app.events.get())
    raise AssertionError("conversation never ended")


@pytest.mark.parametrize("turns, continuous, expected", [
    (["hi", "tell me more", None], True, ["listen", "say", "quiet", "say", "quiet"]),   # silence ends it
    (["hi", "bye"], True, ["listen", "say", "quiet", "say"]),                            # goodbye ends it
    (["hi"], False, ["listen", "say"]),                                                  # switched off
    (["hi", "", "", ""], True, ["listen", "say", "quiet", "quiet", "quiet"]),            # noise gives up, silently
    (["I want to die", "no", None], True, ["listen", "say", "listen", "say", "quiet"]),  # crisis question kept
])
def test_continuous_conversation(turns, continuous, expected):
    app, calls = _voice_app(turns, continuous)
    _drain(app)
    assert calls == expected


def test_steady_noise_does_not_hold_the_recording_open(monkeypatch):
    from mannmitra import audio_io

    levels = iter([0.0] * 10 + [0.4] * 40 + [0.03] * 1000)  # quiet, speech, then noise above the threshold

    class FakeStream:
        def __init__(self, **_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def read(self, n): return np.full((n, 1), next(levels), dtype="float32"), False

    monkeypatch.setattr(audio_io.sd, "InputStream", FakeStream)
    rec = audio_io.Recorder(config.load())
    rec.threshold = 0.02
    audio = rec.record_utterance()
    assert len(audio) / rec.sample_rate < 3.5


def test_moods_look_different_even_while_talking_or_listening():
    import pygame

    from mannmitra.display import MOOD_COLOR

    pygame.font.init()
    font = pygame.font.Font(None, 22)
    for state in ("still", "talking", "listening"):
        frames = set()
        for mood in ("neutral", *MOOD_COLOR):
            face = FaceDisplay(config.load())
            face._next_blink = 1e12
            face.set(expression=mood, talking=state == "talking")
            if state == "listening":
                face.set(expression="listening")
            surface = pygame.Surface((320, 240))
            face.draw(surface, font, 1000.0)
            frames.add(pygame.image.tobytes(surface, "RGB"))
        assert len(frames) == len(MOOD_COLOR) + 1, state


@pytest.mark.parametrize("emotion, intent, expected", [
    ("sad", "chat", "sad"), ("stressed", "chat", "worried"), ("happy", "chat", "happy"),
    ("crisis", "crisis", "caring"), ("sad", "crisis", "caring"), ("neutral", "learning", "thinking")])
def test_face_follows_the_students_emotion(emotion, intent, expected):
    from mannmitra.brain import face_for

    assert face_for({"emotion": emotion, "intent": intent, "expression": "thinking"}) == expected


def test_latin_text_is_not_labelled_marathi():
    from types import SimpleNamespace

    from mannmitra.stt import SpeechToText

    def client(text):
        reply = SimpleNamespace(text=text, language="Marathi")
        return SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=lambda **_: reply)))

    audio = np.zeros(16000, dtype="float32")
    assert SpeechToText(config.load(), client("How much is it?")).transcribe(audio) == ("How much is it?", None)
    assert SpeechToText(config.load(), client("मला मदत करा")).transcribe(audio)[1] == "mr"


class _FakeSMTP:
    """Stands in for Gmail: raises the queued errors first, then accepts mail."""
    errors: list = []
    sent: list = []

    def __init__(self, *_, **__): pass
    def quit(self): pass
    def close(self): pass

    def login(self, user, password):
        assert " " not in password
        if self.errors:
            raise self.errors.pop(0)

    def send_message(self, msg):
        self.sent.append(msg)
        return {}


def _mailer(monkeypatch, errors=()):
    from mannmitra import email_alert

    _FakeSMTP.errors, _FakeSMTP.sent = list(errors), []
    monkeypatch.setattr(email_alert.smtplib, "SMTP_SSL", _FakeSMTP)
    monkeypatch.setattr(email_alert.EmailAlert, "RETRY_SECONDS", 0.05)
    cfg = config.load()
    cfg.alert_email_from, cfg.alert_email_app_password = "me@gmail.com", "abcd efgh ijkl mnop"
    cfg.alert_email_to = "mom@example.com, dad@example.com"
    return email_alert.EmailAlert(cfg)


def test_email_alert_content(monkeypatch):
    mail = _mailer(monkeypatch)
    assert mail.send_alert("मला वाचवा", "sad", {"lat": 18.5, "lng": 73.8}).result(timeout=3) is True
    msg = _FakeSMTP.sent[0]
    body = msg.get_content()
    assert msg["To"] == "mom@example.com, dad@example.com"
    assert "मला वाचवा" in body and "q=18.5,73.8" in body
    assert "abcd" not in msg.as_string()


def test_email_retries_without_internet_but_not_on_wrong_password(monkeypatch):
    import smtplib
    import time

    mail = _mailer(monkeypatch, [OSError("no internet"), OSError("no internet")])
    assert mail.send_alert("help", None, None).result(timeout=3) is False  # first try failed...
    deadline = time.time() + 3
    while not _FakeSMTP.sent and time.time() < deadline:
        time.sleep(0.02)
    assert len(_FakeSMTP.sent) == 1  # ...and it was sent once the connection came back

    mail = _mailer(monkeypatch, [smtplib.SMTPAuthenticationError(535, b"bad")])
    assert mail.send_alert("help", None, None).result(timeout=3) is False
    time.sleep(0.2)
    assert not _FakeSMTP.sent and not mail.retrying


@pytest.mark.parametrize("cloud_ok, cloud_on, errors, location, expected", [
    (True, True, [], {"lat": 1, "lng": 2}, "alert_sent"),
    (True, True, [], None, "alert_sent_no_location"),
    (False, False, [], None, "alert_sent_no_location"),          # only the email got through
    (False, False, [OSError("offline")] * 3, None, "alert_queued"),
    (False, False, ["auth"], None, "alert_failed"),              # never claim help is coming when it is not
])
def test_alert_says_what_really_happened(monkeypatch, cloud_ok, cloud_on, errors, location, expected):
    import smtplib
    import time
    from types import SimpleNamespace

    app, _ = _voice_app([])
    app.email = _mailer(monkeypatch, [smtplib.SMTPAuthenticationError(535, b"") if e == "auth" else e for e in errors])
    app.gps = SimpleNamespace(get_location=lambda: location)
    if location:
        location = {**location, "time": time.time() * 1000, "source": "gps"}
    app.cloud = SimpleNamespace(send_alert=lambda *_: cloud_ok, enabled=cloud_on, phone_location=lambda: None)
    app.telegram = SimpleNamespace(send=lambda *_: False)
    said = []
    app.speaker.say = lambda text, *_, **__: said.append(text)
    app.raise_alert("voice", "help help")
    assert said == [phrase(expected, "en")]


@pytest.mark.parametrize("errors, code", [([], 0), (["auth"], 1)])
def test_setup_email_saves_only_working_settings(monkeypatch, tmp_path, capsys, errors, code):
    import getpass
    import smtplib

    from mannmitra.__main__ import cmd_setup_email

    _mailer(monkeypatch, [smtplib.SMTPAuthenticationError(535, b"") for _ in errors])
    (tmp_path / ".env").write_text("STUDENT_NAME=Aarav\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT_DIR", tmp_path)
    answers = iter(["me@gmail.com", "mom@example.com"])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    monkeypatch.setattr(getpass, "getpass", lambda *_: "abcd efgh ijkl mnop")
    assert cmd_setup_email(config.load(), None) == code
    saved = (tmp_path / ".env").read_text(encoding="utf-8")
    assert ("ALERT_EMAIL_TO" in saved) == (code == 0) and "STUDENT_NAME=Aarav" in saved
    assert "abcdefgh" not in capsys.readouterr().out


@pytest.mark.parametrize("speech_seconds, before, heard, expected", [
    (0.5, 1.0, "hello", "hello"),
    (0.5, 1.0, "fellow mitra", "hello"),
    (0.6, 1.0, "nah must guard", "namaste"),
    (0.5, 1.0, "yellow", None),          # a different word
    (3.0, 1.0, "hello", None),           # part of a sentence
])
def test_greeting_only_counts_on_its_own(monkeypatch, speech_seconds, before, heard, expected):
    import json
    import sys
    from types import SimpleNamespace

    from mannmitra.greetings import GreetingDetector

    recognizer = SimpleNamespace(AcceptWaveform=lambda data: None, FinalResult=lambda: json.dumps({"text": heard}))
    monkeypatch.setitem(sys.modules, "vosk", SimpleNamespace(KaldiRecognizer=lambda *_: recognizer))
    det = GreetingDetector(None, ["hello", "hi", "namaste"])
    rng = np.random.default_rng(0)
    parts = [rng.normal(0, 30, int(16000 * before)), rng.normal(0, 4000, int(16000 * speech_seconds)),
             rng.normal(0, 30, 16000)]
    pcm = np.concatenate(parts).astype(np.int16)
    hits = [h for h in (det.feed(pcm[i:i + 1280]) for i in range(0, len(pcm), 1280)) if h]
    assert hits == ([expected] if expected else [])


def test_greetings_are_optional(tmp_path, caplog):
    from mannmitra.greetings import load_detector

    cfg = config.load()
    cfg.data_dir, cfg.wake_greetings = tmp_path, ""
    assert load_detector(cfg) is None and not caplog.records
    cfg.wake_greetings = "hello"
    assert load_detector(cfg) is None and "get_wakewords.sh" in caplog.text


@pytest.mark.parametrize("gps_age, phone_age, expected", [
    (None, 1, "phone"), (1, None, "gps"), (60, 1, "phone"), (1, 60, "gps"),
    (None, 13 * 60, None), (None, None, None)])  # ages in minutes; 13 hours is too old to use
def test_newest_real_location_wins(gps_age, phone_age, expected):
    import time
    from types import SimpleNamespace

    def loc(source, age):
        return None if age is None else {"lat": 1, "lng": 2, "source": source, "time": (time.time() - age * 60) * 1000}

    app, _ = _voice_app([])
    app.gps = SimpleNamespace(get_location=lambda: loc("gps", gps_age))
    app.cloud = SimpleNamespace(phone_location=lambda: loc("phone", phone_age))
    assert (app._location() or {}).get("source") == expected
    app.gps = SimpleNamespace(get_location=lambda: loc("simulated", 0))
    if phone_age == 1:
        assert app._location()["source"] == "phone"  # a real place always beats the test location


def test_email_shows_how_old_the_location_is(monkeypatch):
    import time

    mail = _mailer(monkeypatch)
    place = {"lat": 18.5, "lng": 73.8, "source": "phone", "accuracy": 12, "time": (time.time() - 3000) * 1000}
    body = mail.compose("help", None, place)[1]
    assert "phone GPS, 50 minutes ago, accurate to about 12 m" in body and "may have moved" in body
    place["time"] = time.time() * 1000
    assert "just now" in mail.compose("help", None, place)[1]


def _groq_error(kind, status, headers=None):
    import groq
    import httpx

    response = httpx.Response(status, headers=headers or {}, request=httpx.Request("POST", "https://x"))
    return getattr(groq, kind)("error", response=response, body=None)


def test_backup_model_takes_over_at_the_limit():
    from mannmitra.model_chain import ModelChain, NoModelAvailable

    used = []

    def request(model):
        used.append(model)
        if model in limited:
            raise _groq_error("RateLimitError", 429, {"retry-after": "800"})
        return model

    chain, limited = ModelChain(["main", "backup", "main"]), {"main"}
    assert chain.call(request) == "backup"
    assert chain.call(request) == "backup"
    assert used == ["main", "backup", "backup"]  # the limited model is not asked again until it is free
    limited.add("backup")
    with pytest.raises(NoModelAvailable):
        chain.call(request)

    def wrong_key(model):
        used.append(model)
        raise _groq_error("AuthenticationError", 401)

    used.clear()
    import groq
    with pytest.raises(groq.AuthenticationError):
        ModelChain(["main", "backup"]).call(wrong_key)
    assert used == ["main"]


@pytest.mark.parametrize("text, emotion", [
    ("I am feeling very sad today", "sad"), ("I am not happy", "sad"), ("I am so happy", "happy"),
    ("मला अभ्यासाचा ताण आला आहे", "stressed"), ("मैं बहुत दुखी हूँ", "sad"), ("I want to die", "crisis"),
    ("मला जगायचं नाही", "crisis"), ("explain gravity", "neutral")])
def test_offline_reply(text, emotion):
    from mannmitra.offline import offline_reply

    for lang in ("en", "hi", "mr"):
        reply = offline_reply(text, lang)
        assert reply["emotion"] == emotion and reply["reply"]
        assert ("14416" in reply["reply"]) == (emotion == "crisis")


def test_crisis_without_ai_still_offers_an_alert():
    app, calls = _voice_app(["I want to die", "yes"])

    def no_ai(*_):
        raise RuntimeError("limit")

    app.brain.respond = no_ai
    alerts = []
    app.raise_alert = lambda *a, **k: alerts.append(a[0])
    app.events.put(("wake",))
    app.handle(app.events.get())
    assert app.pending == "crisis_alert"
    app.handle(app.events.get())
    assert alerts == ["crisis"]


def test_guardian_listeners_start_once_internet_returns(monkeypatch):
    from types import SimpleNamespace

    from firebase_admin import db

    from mannmitra.cloud import Cloud

    internet = {"on": False}
    started = []

    class Ref:
        def __init__(self, path):
            self.path = path

        def child(self, name):
            return Ref(f"{self.path}/{name}")

        def listen(self, callback):
            if not internet["on"]:
                raise ConnectionError("no internet")
            started.append(self.path)
            return SimpleNamespace(close=lambda: None)

    monkeypatch.setattr(db, "reference", Ref)
    cloud = Cloud.__new__(Cloud)
    cloud.cfg, cloud._listeners, cloud.device_ref = SimpleNamespace(device_id="d1"), [], Ref("devices/d1")
    cloud._start_listeners()
    assert started == []
    internet["on"] = True
    cloud._start_listeners()
    cloud._start_listeners()  # never twice
    assert started == ["devices/d1/locationRequest", "alerts/d1"]


@pytest.mark.parametrize("crash, code", [(True, 1), (False, 0)])
def test_exit_code_tells_the_service_to_restart(monkeypatch, crash, code):
    from types import SimpleNamespace

    from mannmitra import __main__ as main, assistant, single_instance

    class App:
        def __init__(self, *_, **__):
            pass

        def run(self, stop):
            if crash:
                raise RuntimeError("mic lost")

    monkeypatch.setattr(assistant, "MannMitra", App)
    monkeypatch.setattr(single_instance, "stop_others", lambda: None)
    monkeypatch.setattr(main.signal, "signal", lambda *_: None)
    cfg = SimpleNamespace(trigger_mode="wakeword", display_enabled=False)
    args = SimpleNamespace(mode=None, fullscreen=False, no_display=True, no_cloud=True)
    assert main.cmd_run(cfg, args) == code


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

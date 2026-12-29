"""MannMitra's main logic: one event loop that handles talking, alerts and guardian requests.

Event sources (each puts events on one queue, handled one at a time so speech never overlaps):
  trigger thread     -> ("wake",)            wake word heard / Enter pressed
  console thread     -> ("text", str)        typed message or !command
  panic button       -> ("panic",)
  Firebase listeners -> ("location_request", data), ("alert_ack", alert_id)
  self               -> ("listen",)          follow-up question needs an answer
                        ("continue",)        keep chatting without the wake word
"""
from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError

from .brain import face_for
from .offline import offline_reply
from .prompts import phrase
from .safety import is_emergency, parse_yes_no

log = logging.getLogger(__name__)

HELP_TEXT = """Commands: type a message to chat | Enter = speak (keyboard mode)
  !panic   simulate the panic button      !locreq  simulate a guardian location request
  !ack     simulate guardian acknowledging an alert      !reset  forget the conversation      !quit"""


class WakeWordTrigger(threading.Thread):
    """Listens for the wake word only while 'armed' (the assistant is idle)."""

    def __init__(self, listener, events: queue.Queue):
        super().__init__(daemon=True, name="wakeword")
        self.listener = listener
        self.events = events
        self.armed = threading.Event()
        self.mic_free = threading.Event()
        self.mic_free.set()

    def run(self):
        while True:
            self.armed.wait()
            self.mic_free.clear()
            try:
                heard = self.listener.wait(should_stop=lambda: not self.armed.is_set())
            except Exception as exc:
                log.error("Wake word listener error: %s", exc)
                heard = False
                threading.Event().wait(2)
            finally:
                self.mic_free.set()
            if heard:
                self.armed.clear()
                self.events.put(("wake",))

    def arm(self):
        self.armed.set()

    def disarm(self):
        self.armed.clear()
        self.mic_free.wait(timeout=2)  # let the wake-word stream close before recording


class ConsoleInput(threading.Thread):
    def __init__(self, events: queue.Queue, enter_to_talk: bool):
        super().__init__(daemon=True, name="console")
        self.events = events
        self.enter_to_talk = enter_to_talk

    def run(self):
        while True:
            try:
                line = input().strip()
            except (EOFError, KeyboardInterrupt):
                return
            if line:
                self.events.put(("text", line))
            elif self.enter_to_talk:
                self.events.put(("wake",))


class MannMitra:
    def __init__(self, cfg, display, use_cloud: bool = True):
        from groq import Groq

        from .audio_io import Recorder
        from .brain import Brain
        from .cloud import Cloud
        from .email_alert import EmailAlert
        from .emotion import VoiceEmotionAnalyzer
        from .gps import GPSReader
        from .panic_button import start_panic_button
        from .stt import SpeechToText
        from .telegram_alert import TelegramAlert
        from .tts import Speaker

        if not cfg.groq_api_key:
            raise SystemExit("GROQ_API_KEY is missing. Copy .env.example to .env and add your key.")

        self.cfg = cfg
        self.display = display
        self.events: queue.Queue = queue.Queue()
        self.lang = cfg.default_language
        self.pending: str | None = None   # "location_share" | "crisis_alert"
        self.voice_mode = cfg.trigger_mode in ("wakeword", "keyboard")
        self.last_emotion = "neutral"
        self.busy = False
        self._chat_over = False     # set when the student says goodbye
        self._noise_turns = 0       # follow-up turns in a row that were only noise
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai")
        self._heard_at: float | None = None
        self._face_gen = 0
        self._last_face = "neutral"

        client = Groq(api_key=cfg.groq_api_key, timeout=12, max_retries=0)  # backup models instead of retries
        self.brain = Brain(cfg, client)
        self.speaker = Speaker(cfg)
        self.gps = GPSReader(cfg)
        self.telegram = TelegramAlert(cfg)
        self.email = EmailAlert(cfg)
        if not use_cloud:
            cfg.firebase_enabled = False
        self.cloud = Cloud(cfg, on_event=lambda kind, data: self.events.put((kind, data)))

        self.recorder = self.stt = self.emotion = None
        if self.voice_mode:
            self.recorder = Recorder(cfg)
            self.stt = SpeechToText(cfg, client)
            self.emotion = VoiceEmotionAnalyzer(cfg.sample_rate)

        self.wake_trigger = None
        if cfg.trigger_mode == "wakeword":
            from .wakeword import WakeWordListener

            listener = WakeWordListener(cfg)
            self.wake_name = listener.names[0]
            self.wake_trigger = WakeWordTrigger(listener, self.events)

        self.button = start_panic_button(cfg.panic_button_pin, lambda: self.events.put(("panic",)))

        # Keyboard mode: Space/Enter in the face window also starts listening
        # (the window takes keyboard focus when it opens).
        if cfg.trigger_mode == "keyboard" and hasattr(display, "on_talk"):
            display.on_talk = self._talk_key
            display.idle_caption = "Press SPACE to talk"
        elif cfg.trigger_mode == "wakeword" and hasattr(display, "idle_caption"):
            display.idle_caption = f"Say '{self.wake_name}'"

    def _talk_key(self):
        if not self.busy and self.events.empty():
            self.events.put(("wake",))

    # ================================================================== main loop
    def run(self, stop_event: threading.Event):
        self.gps.start()
        self.cloud.start()
        self.display.set(online=self.cloud.online if self.cloud.enabled else None)
        if self.emotion:
            threading.Thread(target=self.emotion.warm_up, daemon=True, name="warmup").start()
        if self.recorder:
            self.recorder.calibrate()
        if self.wake_trigger:
            self.wake_trigger.start()
        if sys.stdin and sys.stdin.isatty():
            ConsoleInput(self.events, enter_to_talk=self.cfg.trigger_mode == "keyboard").start()

        self._say(phrase("greeting", self.lang, name=self.cfg.student_name), "happy", cache=True)
        self._print_prompt()

        while not stop_event.is_set():
            if self.wake_trigger and self.events.empty():
                self.wake_trigger.arm()
            try:
                event = self.events.get(timeout=0.5)
            except queue.Empty:
                if self.cloud.enabled:
                    self.display.set(online=self.cloud.online)
                continue
            if self.wake_trigger:
                self.wake_trigger.disarm()
            self.busy = True
            self._face_gen += 1
            self._last_face = "neutral"
            try:
                if self.handle(event) == "quit":
                    stop_event.set()
            except Exception as exc:
                log.exception("Error while handling %s: %s", event[0], exc)
            finally:
                self.busy = False
            self._idle(self._last_face)
            self._print_prompt()

        self.shutdown()

    def shutdown(self):
        self.cloud.stop()
        self.gps.stop()
        self.display.set(expression="sleep", caption="Bye!")

    def _print_prompt(self):
        if self.pending or not self.events.empty():
            return
        if self.cfg.trigger_mode == "keyboard":
            print("[Press SPACE in the face window (or Enter here) to speak, or type a message]", flush=True)
        elif self.cfg.trigger_mode == "text":
            print("[Type a message]", flush=True)
        else:
            print(f"[Say '{self.wake_name}' to talk]", flush=True)

    # ================================================================== event handling
    def handle(self, event):
        kind = event[0]
        if kind in ("wake", "listen", "continue"):
            if self.voice_mode:
                self.listen_and_respond(follow_up=kind == "continue")
        elif kind == "text":
            return self.process(event[1])
        elif kind == "panic":
            self.raise_alert("button", "Panic button pressed")
        elif kind == "location_request":
            self.pending = "location_share"
            self._say(phrase("location_question", self.lang), "caring", cache=True)
            self._follow_up()
        elif kind == "alert_ack":
            self._say(phrase("alert_ack", self.lang), "caring", cache=True)
        return None

    def listen_and_respond(self, follow_up: bool = False):
        """follow_up: the conversation is already going, so silence or noise just ends it quietly."""
        if follow_up:
            time.sleep(0.3)  # let the speaker (Bluetooth plays with a delay) finish, or we hear ourselves
        else:
            self._noise_turns = 0
        self._chat_over = False
        self.display.set(expression="listening", caption="Listening...")
        print("🎤 Listening... speak now", flush=True)
        audio = self.recorder.record_utterance(self.cfg.follow_up_seconds, quiet=True) if follow_up \
            else self.recorder.record_utterance()
        heard_at = time.perf_counter()
        if audio is None:
            if self.pending:
                self._say(phrase("not_heard", self.lang), "neutral", cache=True)
                self._follow_up()
            else:
                self._idle()
            return
        self.display.set(expression="thinking", caption="Thinking...")
        cues_job = self._pool.submit(self.emotion.analyze, audio)  # runs while the speech is recognised
        try:
            text, lang = self.stt.transcribe(audio)
        except Exception as exc:
            log.error("Speech-to-text failed: %s", exc)
            self._say(phrase("error", self.lang), "sad", cache=True)
            return
        if not text and follow_up and not self.pending:
            self._noise_turns += 1
            if self._noise_turns < 3:
                self._keep_listening()
            return
        if not text:
            self._say(phrase("not_heard", self.lang), "neutral", cache=True)
            if self.pending:
                self._follow_up()
            return
        print(f"You: {text}", flush=True)
        self._noise_turns = 0
        try:
            cues = cues_job.result(timeout=1.0)  # only a hint: never keep the student waiting for it
        except Exception:
            cues = None
        self._heard_at = heard_at
        self.process(text, voice_hint=cues["hint"] if cues else None, lang_hint=lang)
        self._heard_at = None
        self._keep_listening()

    def _keep_listening(self):
        """Continue the conversation without the wake word."""
        if self.cfg.continuous_chat and not self.pending and not self._chat_over:
            self.events.put(("continue",))

    def process(self, text: str, voice_hint: str | None = None, lang_hint: str | None = None):
        # ---- test commands ----
        cmd = text.strip().lower()
        if cmd.startswith("!"):
            return self._command(cmd)

        # ---- answer to a question we asked ----
        if self.pending:
            answer = parse_yes_no(text)
            pending, self.pending = self.pending, None
            if answer is not None:
                if pending == "location_share":
                    self._answer_location(answer)
                elif pending == "crisis_alert":
                    if answer:
                        self.raise_alert("crisis", f"{self.cfg.student_name} asked for support (distress detected)")
                    else:
                        self._say(phrase("crisis_declined", self.lang), "caring", cache=True)
                return None
            if pending == "location_share":  # unclear answer: never share without a clear yes
                self._answer_location(False)

        # ---- emergency words: alert immediately, no AI needed ----
        if is_emergency(text):
            self.raise_alert("voice", text)
            return None

        # ---- normal conversation ----
        self.display.set(expression="thinking", caption="Thinking...")
        try:
            result = self.brain.respond(text, voice_hint, lang_hint)
        except Exception as exc:
            log.error("AI not available, using a simple offline reply: %s", exc)
            result = offline_reply(text, lang_hint or self.lang)

        self.lang = result["language"]
        self.last_emotion = result["emotion"]
        if result["reply"]:
            self._say(result["reply"], face_for(result))
        self.cloud.log_mood(result["emotion"])

        if result["alert"]:
            self.raise_alert("voice", text, mood=result["emotion"])
        elif result["intent"] == "crisis":
            self.pending = "crisis_alert"   # the reply asked whether to inform the trusted contact
            self._follow_up()
        elif result["intent"] == "goodbye":
            self.brain.reset()
            self._chat_over = True
        return None

    def _command(self, cmd: str):
        if cmd == "!quit":
            return "quit"
        if cmd == "!panic":
            self.raise_alert("button", "Panic button pressed (test)")
        elif cmd == "!locreq":
            self.events.put(("location_request", {"status": "pending", "requestedAt": "local-test"}))
        elif cmd == "!ack":
            self.events.put(("alert_ack", "local-test"))
        elif cmd == "!reset":
            self.brain.reset()
            print("(conversation cleared)")
        else:
            print(HELP_TEXT)
        return None

    # ================================================================== safety actions
    MAX_LOCATION_AGE = 12 * 3600 * 1000   # ms; older than this is more misleading than useful
    RECENT_LOCATION = 15 * 60 * 1000      # ms; older than this, also ask the student to say where they are

    def _location(self) -> dict | None:
        """Newest real position (GPS module or the student's phone), else the test location, else None."""
        gps, phone = self.gps.get_location(), self.cloud.phone_location()
        now = time.time() * 1000
        real = [loc for loc in (gps, phone)
                if loc and loc.get("source") != "simulated" and now - loc["time"] < self.MAX_LOCATION_AGE]
        if real:
            return max(real, key=lambda loc: loc["time"])
        return gps if gps and gps.get("source") == "simulated" else None

    def raise_alert(self, kind: str, message: str, mood: str | None = None):
        self.display.set(expression="alert", caption="Sending alert...")
        location = self._location()
        recent = bool(location) and time.time() * 1000 - location["time"] < self.RECENT_LOCATION
        mood = mood or self.last_emotion
        email_job = self.email.send_alert(message, mood, location)  # runs while the dashboard alert is sent
        delivered = self.cloud.send_alert(kind, message, mood, location)
        maps = f"\nhttps://maps.google.com/?q={location['lat']},{location['lng']}" if location else ""
        tg = self.telegram.send(f"🚨 MannMitra alert from {self.cfg.student_name}: {message}{maps}", location)

        sent = delivered or tg
        if not sent:  # wait for the email only when nothing else got through
            try:
                sent = email_job.result(timeout=20)
            except TimeoutError:
                pass
        if sent:
            self._say(phrase("alert_sent" if recent else "alert_sent_no_location", self.lang), "caring", cache=True)
        elif self.cloud.enabled or self.email.retrying or not email_job.done():
            self._say(phrase("alert_queued", self.lang), "caring", cache=True)
        else:
            log.warning("Alert could not be delivered: Firebase, email and Telegram are not configured or were rejected")
            self._say(phrase("alert_failed", self.lang), "caring", cache=True)

    def _answer_location(self, share: bool):
        if not share:
            self.cloud.answer_location_request(None, shared=False)
            self._say(phrase("location_declined", self.lang), "neutral", cache=True)
            return
        location = self._location()
        self.cloud.answer_location_request(location, shared=True)
        key = "location_shared" if location else "location_unavailable"
        self._say(phrase(key, self.lang), "caring", cache=True)

    # ================================================================== helpers
    def _follow_up(self):
        """Ask the student for an answer right away (voice), or wait for the next typed line."""
        if self.voice_mode:
            self.events.put(("listen",))
        else:
            print("[Type yes or no]", flush=True)

    def _say(self, text: str, expression: str = "neutral", cache: bool = False):
        def started():
            self.display.set(expression=expression, caption="", talking=True)
            if self._heard_at:
                log.info("Reply started %.1f s after you stopped speaking",
                         time.perf_counter() - self._heard_at + self.cfg.silence_seconds)
                self._heard_at = None

        self.speaker.say(
            text, self.lang,
            on_start=started,
            on_end=lambda: self.display.set(talking=False),
            cache=cache,
        )
        self._last_face = expression if expression != "alert" else "caring"
        self.display.set(expression=self._last_face, caption="")

    def _idle(self, expression: str = "neutral"):
        """Keep the reply's face for a few seconds, then relax to neutral
        (unless something else has changed the face meanwhile)."""
        self.display.set(expression=expression if expression != "alert" else "caring", caption="")
        self._face_gen += 1
        gen = self._face_gen

        def relax():
            if gen == self._face_gen and not self.busy:
                self.display.set(expression="neutral")

        timer = threading.Timer(4.0, relax)
        timer.daemon = True
        timer.start()

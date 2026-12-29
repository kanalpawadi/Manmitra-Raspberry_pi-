"""Conversation with the Groq LLM, returning a structured reply."""
from __future__ import annotations

import collections
import json
import logging

from .model_chain import ModelChain
from .prompts import build_system_prompt

log = logging.getLogger(__name__)

EXPRESSIONS = {"happy", "sad", "thinking", "caring", "neutral", "excited"}
EMOTIONS = {"happy", "sad", "angry", "stressed", "anxious", "neutral", "excited", "crisis"}
INTENTS = {"chat", "learning", "help_request", "crisis", "goodbye"}
LANGS = {"en", "hi", "mr"}


def parse_reply(raw: str, fallback_lang: str) -> dict:
    """Validate the model's JSON and fill safe defaults for anything missing or wrong."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except (ValueError, TypeError):
        data = {"reply": (raw or "").strip()}

    reply = str(data.get("reply") or "").strip()
    lang = data.get("language") if data.get("language") in LANGS else fallback_lang
    emotion = data.get("emotion") if data.get("emotion") in EMOTIONS else "neutral"
    expression = data.get("expression") if data.get("expression") in EXPRESSIONS else "neutral"
    intent = data.get("intent") if data.get("intent") in INTENTS else "chat"
    alert = data.get("alert") is True
    if emotion == "crisis":
        intent = "crisis"
    if intent == "crisis":
        expression = "caring"
    return {"reply": reply, "language": lang, "emotion": emotion,
            "expression": expression, "intent": intent, "alert": alert}


def face_for(result: dict) -> str:
    """Face for a reply: the student's emotion when there is one, else the expression the AI chose."""
    if result["intent"] == "crisis":
        return "caring"
    return {"sad": "sad", "stressed": "worried", "anxious": "worried", "angry": "caring",
            "happy": "happy", "excited": "excited"}.get(result["emotion"], result["expression"])


class Brain:
    HISTORY_TURNS = 8

    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.models = ModelChain([cfg.llm_model, *cfg.llm_backups])
        self.system_prompt = build_system_prompt(cfg.student_name, cfg.counsellor_phone)
        self.history: collections.deque = collections.deque(maxlen=self.HISTORY_TURNS * 2)

    def respond(self, text: str, voice_hint: str | None, lang_hint: str | None) -> dict:
        user_msg = text
        notes = []
        if lang_hint:
            notes.append(f"speech recogniser guessed language: {lang_hint}")
        if voice_hint:
            notes.append(f"voice cues: {voice_hint}")
        if notes:
            user_msg = f"{text}\n[{'; '.join(notes)}]"

        messages = [{"role": "system", "content": self.system_prompt},
                    *self.history,
                    {"role": "user", "content": user_msg}]

        def ask(model: str):
            # Reasoning model: keep thinking short so voice replies stay fast, and leave
            # enough tokens for the reasoning plus the JSON answer.
            extra = {"reasoning_effort": "low"} if "gpt-oss" in model else {}
            return self.client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.6,
                max_tokens=1024,
                response_format={"type": "json_object"},
                **extra,
            )

        completion = self.models.call(ask)
        raw = completion.choices[0].message.content or ""
        result = parse_reply(raw, lang_hint or self.cfg.default_language)

        self.history.append({"role": "user", "content": text})
        self.history.append({"role": "assistant", "content": json.dumps(result, ensure_ascii=False)})
        log.info("AI -> %s / %s / %s", result["intent"], result["emotion"], result["expression"])
        return result

    def reset(self) -> None:
        self.history.clear()

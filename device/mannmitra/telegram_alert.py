"""Optional backup alert through a Telegram bot (free)."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


class TelegramAlert:
    def __init__(self, cfg):
        self.token = cfg.telegram_bot_token
        self.chat_id = cfg.telegram_chat_id
        self.enabled = bool(self.token and self.chat_id)

    def send(self, text: str, location: dict | None) -> bool:
        if not self.enabled:
            return False
        base = f"https://api.telegram.org/bot{self.token}"
        try:
            r = requests.post(f"{base}/sendMessage", json={"chat_id": self.chat_id, "text": text}, timeout=10)
            r.raise_for_status()
            if location:
                requests.post(f"{base}/sendLocation", timeout=10, json={
                    "chat_id": self.chat_id, "latitude": location["lat"], "longitude": location["lng"]})
            return True
        except requests.RequestException as exc:
            log.warning("Telegram alert failed: %s", exc)
            return False

"""Email alerts to the trusted contact through Gmail (free, needs a Gmail App Password)."""
from __future__ import annotations

import logging
import smtplib
import ssl
import threading
import time
from concurrent.futures import Future
from email.message import EmailMessage

log = logging.getLogger(__name__)


class EmailAlert:
    HOST, PORT = "smtp.gmail.com", 465
    RETRY_SECONDS = 30
    MAX_TRIES = 120  # about an hour without internet

    def __init__(self, cfg):
        self.cfg = cfg
        self.sender = cfg.alert_email_from
        self.password = cfg.alert_email_app_password.replace(" ", "")  # Google shows it in groups of four
        self.recipients = [a.strip() for a in cfg.alert_email_to.split(",") if a.strip()]
        self.enabled = bool(self.sender and self.password and self.recipients)
        self.retrying = False

    def _connect(self) -> smtplib.SMTP_SSL:
        server = smtplib.SMTP_SSL(self.HOST, self.PORT, timeout=15, context=ssl.create_default_context())
        try:
            server.login(self.sender, self.password)
        except Exception:
            server.close()
            raise
        return server

    def check_login(self) -> None:
        self._connect().quit()

    def send_now(self, subject: str, body: str) -> None:
        """Send one email; raises if it could not be sent."""
        msg = EmailMessage()
        msg["Subject"] = " ".join(subject.split())
        msg["From"] = self.sender
        msg["To"] = ", ".join(self.recipients)
        msg["X-Priority"] = "1"
        msg.set_content(body)
        server = self._connect()
        try:
            refused = server.send_message(msg)
        finally:
            server.close()
        if refused:
            log.warning("Email refused for: %s", ", ".join(refused))

    def compose(self, message: str, mood: str | None, location: dict | None) -> tuple[str, str]:
        name = self.cfg.student_name
        lines = [f"{name} may need help. MannMitra sent this alert automatically.", "",
                 f"Reason: {message}", f"Mood: {mood or 'unknown'}",
                 f"Time: {time.strftime('%d %b %Y, %I:%M %p')}"]
        if location:
            lines.append(f"Location: https://maps.google.com/?q={location['lat']},{location['lng']}")
            source = {"phone": "phone GPS", "gps": "GPS module", "laptop": "laptop Wi-Fi"}.get(location.get("source"))
            minutes = max(0, round((time.time() * 1000 - location.get("time", 0)) / 60000))
            if source:
                age = "just now" if minutes < 2 else f"{minutes} minutes ago" if minutes < 120 \
                    else f"about {round(minutes / 60)} hours ago"
                near = f", accurate to about {location['accuracy']} m" if location.get("accuracy") else ""
                lines.append(f"Location source: {source}, {age}{near}")
            if minutes > 15 and source:
                lines.append(f"This location is old: {name} may have moved since then.")
            if location.get("source") == "simulated":
                lines.append("(This is a test location, not a real one.)")
        else:
            lines.append("Location: not available")
        if self.cfg.dashboard_url:
            lines += ["", f"Dashboard: {self.cfg.dashboard_url}"]
        lines += ["", f"Please contact {name} now. In an emergency in India, call 112."]
        return f"🚨 MannMitra alert: {name} may need help", "\n".join(lines)

    def send_alert(self, message: str, mood: str | None, location: dict | None) -> Future:
        """Send in the background. The result is True/False for the first try; it keeps retrying after that."""
        first: Future = Future()
        if not self.enabled:
            first.set_result(False)
            return first
        subject, body = self.compose(message, mood, location)

        def work():
            for attempt in range(self.MAX_TRIES):
                try:
                    self.send_now(subject, body)
                    log.info("Alert email sent")
                    self.retrying = False
                    if not first.done():
                        first.set_result(True)
                    return
                except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused) as exc:
                    log.error("Alert email rejected (%s). Run: python -m mannmitra setup-email", type(exc).__name__)
                    break  # wrong password or address: trying again cannot help
                except Exception as exc:
                    if attempt == 0:
                        log.warning("Alert email failed, will retry: %s", exc)
                    self.retrying = True
                    if not first.done():
                        first.set_result(False)
                    time.sleep(self.RETRY_SECONDS)
            self.retrying = False
            if not first.done():
                first.set_result(False)

        threading.Thread(target=work, daemon=True, name="email-alert").start()
        return first

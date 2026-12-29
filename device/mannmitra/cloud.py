"""Firebase link: alerts, location sharing, guardian push notifications, offline retry queue.

Database layout (Realtime Database):
  devices/{deviceId}        name, studentName, guardianUid, lastSeen, location{}, locationRequest{}
  alerts/{deviceId}/{id}    type, message, mood, location{}, createdAt, status(new|acknowledged)
  moods/{deviceId}/{id}     emotion, time
  phoneLocations/{deviceId} lat, lng, accuracy, time (sent by the student's phone, share.html)
  students/{uid}            deviceId
  guardians/{uid}           profile{name,email}, deviceId, fcmTokens{token: true}

The device uses the Admin SDK (service account). The guardian dashboard is limited by
dashboard/database.rules.json.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid

log = logging.getLogger(__name__)


def _now_ms() -> int:
    return int(time.time() * 1000)


class Cloud:
    HEARTBEAT_SECONDS = 60
    RETRY_SECONDS = 15

    def __init__(self, cfg, on_event):
        """on_event(kind, data) is called from background threads for
        'location_request' and 'alert_ack'."""
        self.cfg = cfg
        self.on_event = on_event
        self.enabled = False
        self.online = False
        self._queue_file = cfg.data_dir / "pending_alerts.json"
        self._queue_lock = threading.Lock()
        self._stop = threading.Event()
        self._listeners = []
        self._last_request_at = None
        self._phone: dict | None = None  # last known phone location, also used when offline

        if not cfg.firebase_enabled:
            log.info("Firebase disabled (FIREBASE_ENABLED=false): alerts are only printed/sent to Telegram")
            return
        if not cfg.firebase_credentials.exists() or not cfg.firebase_db_url:
            log.warning("Firebase not configured (missing %s or FIREBASE_DB_URL): running without cloud",
                        cfg.firebase_credentials)
            return

        import firebase_admin
        from firebase_admin import credentials

        if not firebase_admin._apps:
            firebase_admin.initialize_app(credentials.Certificate(str(cfg.firebase_credentials)),
                                          {"databaseURL": cfg.firebase_db_url, "httpTimeout": 10})
        self.enabled = True

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if not self.enabled:
            return
        from firebase_admin import db

        self.device_ref = db.reference(f"devices/{self.cfg.device_id}")
        self._heartbeat(first=True)
        self._start_listeners()
        threading.Thread(target=self._refresh_phone, daemon=True, name="phone-location").start()
        threading.Thread(target=self._heartbeat_loop, daemon=True, name="cloud-heartbeat").start()
        threading.Thread(target=self._retry_loop, daemon=True, name="cloud-retry").start()

    def _start_listeners(self) -> None:
        """Listen for guardian requests. Called again by the heartbeat when there was no internet at power-on."""
        from firebase_admin import db

        wanted = [(self.device_ref.child("locationRequest"), self._on_location_request),
                  (db.reference(f"alerts/{self.cfg.device_id}"), self._on_alert_change)]
        try:
            for ref, callback in wanted[len(self._listeners):]:
                self._listeners.append(ref.listen(callback))
        except Exception as exc:
            log.warning("Could not start Firebase listeners (will try again): %s", exc)

    def stop(self) -> None:
        self._stop.set()
        for listener in self._listeners:
            try:
                listener.close()
            except Exception:
                pass

    def _heartbeat(self, first: bool = False) -> None:
        try:
            data = {"lastSeen": _now_ms(), "studentName": self.cfg.student_name}
            if first:
                data["name"] = f"MannMitra ({self.cfg.student_name})"
            self.device_ref.update(data)
            if not self.online:
                log.info("Connected to Firebase")
            self.online = True
        except Exception as exc:
            if self.online or first:
                log.warning("Firebase unreachable: %s", exc)
            self.online = False

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(self.HEARTBEAT_SECONDS):
            self._heartbeat()
            if self.online and len(self._listeners) < 2:
                self._start_listeners()
            self._refresh_phone()

    # ------------------------------------------------------------------ alerts + offline queue
    def _load_queue(self) -> list:
        try:
            return json.loads(self._queue_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return []

    def _save_queue(self, items: list) -> None:
        self._queue_file.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    def send_alert(self, kind: str, message: str, mood: str | None, location: dict | None) -> bool:
        """Saves the alert locally first, then tries to upload. Returns True if it reached Firebase."""
        alert_id = f"{_now_ms()}-{uuid.uuid4().hex[:6]}"
        alert = {"type": kind, "message": message[:500], "mood": mood or "unknown",
                 "location": location, "createdAt": _now_ms(), "status": "new"}
        log.warning("ALERT [%s] %s | location=%s", kind, message, location)
        if not self.enabled:
            return False
        with self._queue_lock:
            items = self._load_queue()
            items.append({"id": alert_id, "alert": alert})
            self._save_queue(items)
        return self._flush() and alert_id not in {i["id"] for i in self._load_queue()}

    def _flush(self) -> bool:
        from firebase_admin import db

        with self._queue_lock:
            items = self._load_queue()
            remaining = []
            for item in items:
                try:
                    db.reference(f"alerts/{self.cfg.device_id}/{item['id']}").set(item["alert"])
                    if item["alert"].get("location"):
                        self.device_ref.child("location").set(item["alert"]["location"])
                    self._push_to_guardian(item["alert"])
                    self.online = True
                except Exception as exc:
                    log.warning("Alert upload failed, will retry: %s", exc)
                    self.online = False
                    remaining.append(item)
            self._save_queue(remaining)
            return not remaining

    def _retry_loop(self) -> None:
        while not self._stop.wait(self.RETRY_SECONDS):
            if self._load_queue():
                self._flush()

    def pending_alerts(self) -> int:
        return len(self._load_queue())

    # ------------------------------------------------------------------ push notifications (FCM)
    def _guardian_uid(self) -> str | None:
        return self.device_ref.child("guardianUid").get()

    def _push_to_guardian(self, alert: dict) -> None:
        from firebase_admin import db, messaging

        uid = self._guardian_uid()
        if not uid:
            log.warning("No guardian linked: run  python -m mannmitra link-guardian <email>")
            return
        tokens = db.reference(f"guardians/{uid}/fcmTokens").get() or {}
        if not tokens:
            log.info("Guardian has not enabled notifications on the dashboard yet")
            return

        title = f"🚨 MannMitra alert: {self.cfg.student_name}"
        body = alert["message"] or "Help requested"
        if alert.get("location"):
            body += " (location shared)"
        options = messaging.WebpushFCMOptions(link=self.cfg.dashboard_url) \
            if self.cfg.dashboard_url.startswith("https://") else None

        for token in list(tokens):
            msg = messaging.Message(
                token=token,
                notification=messaging.Notification(title=title, body=body),
                webpush=messaging.WebpushConfig(
                    notification=messaging.WebpushNotification(title=title, body=body, require_interaction=True),
                    fcm_options=options),
                data={"type": "alert", "deviceId": self.cfg.device_id},
            )
            try:
                messaging.send(msg)
            except (messaging.UnregisteredError, ValueError):
                db.reference(f"guardians/{uid}/fcmTokens/{token}").delete()  # stale token
            except Exception as exc:
                log.warning("Push notification failed: %s", exc)

    # ------------------------------------------------------------------ phone location
    def _refresh_phone(self) -> None:
        from firebase_admin import db

        try:
            data = db.reference(f"phoneLocations/{self.cfg.device_id}").get()
        except Exception as exc:
            log.debug("Phone location not refreshed: %s", exc)
            return  # keep the last known one
        if isinstance(data, dict) and {"lat", "lng", "time"} <= data.keys():
            self._phone = {"lat": data["lat"], "lng": data["lng"], "accuracy": data.get("accuracy", 0),
                           "time": int(data["time"]), "source": "phone"}
        else:
            self._phone = None  # sharing was stopped

    def phone_location(self, wait_seconds: float = 3.0) -> dict | None:
        """The student's phone position, refreshed first if that is quick."""
        if not self.enabled:
            return None
        job = threading.Thread(target=self._refresh_phone, daemon=True, name="phone-location")
        job.start()
        job.join(wait_seconds)
        return dict(self._phone) if self._phone else None

    # ------------------------------------------------------------------ location sharing
    def _on_location_request(self, event) -> None:
        try:
            req = self.device_ref.child("locationRequest").get() or {}
        except Exception:
            return
        if req.get("status") == "pending" and req.get("requestedAt") != self._last_request_at:
            self._last_request_at = req.get("requestedAt")
            self.on_event("location_request", req)

    def answer_location_request(self, location: dict | None, shared: bool) -> None:
        if not self.enabled:
            return
        try:
            if shared and location:
                self.device_ref.child("location").set(location)
                status = "shared"
            else:
                status = "declined" if not shared else "unavailable"
            self.device_ref.child("locationRequest").update({"status": status, "respondedAt": _now_ms()})
        except Exception as exc:
            log.warning("Could not answer location request: %s", exc)

    # ------------------------------------------------------------------ alert acknowledgements
    def _on_alert_change(self, event) -> None:
        path = (event.path or "/").strip("/")
        if not path:  # initial snapshot
            return
        parts = path.split("/")
        acked = (len(parts) == 2 and parts[1] == "status" and event.data == "acknowledged") or \
                (len(parts) == 1 and isinstance(event.data, dict) and event.data.get("status") == "acknowledged"
                 and event.event_type == "patch")
        if acked:
            self.on_event("alert_ack", parts[0])

    # ------------------------------------------------------------------ mood log
    def log_mood(self, emotion: str) -> None:
        if not (self.enabled and self.cfg.log_moods):
            return
        threading.Thread(target=self._push_mood, args=(emotion,), daemon=True, name="mood").start()

    def _push_mood(self, emotion: str) -> None:
        from firebase_admin import db

        try:
            db.reference(f"moods/{self.cfg.device_id}").push({"emotion": emotion, "time": _now_ms()})
        except Exception as exc:
            log.debug("Mood log failed: %s", exc)

    # ------------------------------------------------------------------ setup helper
    def link_student(self, email: str) -> str:
        """Let this account's phone send its location to this device (only one phone at a time)."""
        from firebase_admin import auth, db

        if not self.enabled:
            raise RuntimeError("Firebase is not configured; check .env and the service-account file")
        user = auth.get_user_by_email(email)
        device = db.reference(f"devices/{self.cfg.device_id}")
        old = device.child("studentUid").get()
        if old and old != user.uid:
            db.reference(f"students/{old}/deviceId").delete()
            db.reference(f"phoneLocations/{self.cfg.device_id}").delete()
        device.update({"studentUid": user.uid})
        db.reference(f"students/{user.uid}/deviceId").set(self.cfg.device_id)
        return user.uid

    def link_guardian(self, email: str) -> str:
        from firebase_admin import auth, db

        if not self.enabled:
            raise RuntimeError("Firebase is not configured; check .env and the service-account file")
        user = auth.get_user_by_email(email)
        db.reference(f"devices/{self.cfg.device_id}").update(
            {"guardianUid": user.uid, "studentName": self.cfg.student_name})
        db.reference(f"guardians/{user.uid}/deviceId").set(self.cfg.device_id)
        return user.uid

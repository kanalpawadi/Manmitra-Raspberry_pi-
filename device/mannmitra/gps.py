"""GPS reader: parses NMEA sentences from a serial/USB GPS module in a background thread."""
from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)


class GPSReader(threading.Thread):
    def __init__(self, cfg):
        super().__init__(daemon=True, name="gps")
        self.cfg = cfg
        self._lock = threading.Lock()
        self._fix: dict | None = None
        self._stop = threading.Event()

    def run(self):
        if not self.cfg.gps_port:
            if self.cfg.location_source in ("auto", "windows") and os.name == "nt":
                self._run_windows_location()
                return
            log.info("GPS_PORT not set: GPS disabled%s",
                     " (using simulated location)" if self.cfg.sim_lat is not None else "")
            return
        import pynmea2
        import serial

        warned = False
        while not self._stop.is_set():
            try:
                with serial.Serial(self.cfg.gps_port, self.cfg.gps_baud, timeout=2) as port:
                    log.info("GPS connected on %s", self.cfg.gps_port)
                    warned = False
                    while not self._stop.is_set():
                        line = port.readline().decode("ascii", errors="ignore").strip()
                        if line.startswith("$"):
                            self._handle(line, pynmea2)
            except Exception as exc:
                if not warned:  # once per outage, so the log is not flooded without a GPS
                    log.warning("GPS not available (%s), will keep retrying", exc)
                    warned = True
                self._stop.wait(5)

    def _run_windows_location(self) -> None:
        """Development on a Windows laptop: use the Windows location service (Wi-Fi based,
        roughly 20-100 m) through a small PowerShell script, refreshed every minute."""
        script = Path(__file__).with_name("winlocation.ps1")
        log.info("Using the laptop's Windows location service")
        warned = False
        while not self._stop.is_set():
            try:
                out = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                    capture_output=True, text=True, timeout=40,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).stdout.strip().splitlines()
                line = out[-1] if out else "ERR,no output"
                if line.startswith("ERR"):
                    if not warned:
                        log.warning("Laptop location unavailable (%s). Turn on Settings > Privacy & security > "
                                    "Location, including 'Let desktop apps access your location'.", line[4:])
                        warned = True
                else:
                    lat, lng, acc = line.split(",")
                    with self._lock:
                        first = self._fix is None
                        self._fix = {"lat": round(float(lat), 6), "lng": round(float(lng), 6),
                                     "accuracy": int(float(acc)), "time": int(time.time() * 1000),
                                     "source": "laptop"}
                    if first:
                        log.info("Laptop location found (accuracy about %s m)", acc)
                    warned = False
            except Exception as exc:
                log.warning("Laptop location error: %s", exc)
            self._stop.wait(60)

    def _handle(self, line: str, pynmea2) -> None:
        try:
            msg = pynmea2.parse(line)
        except pynmea2.ParseError:
            return
        kind = getattr(msg, "sentence_type", "")
        valid = (kind == "GGA" and int(msg.gps_qual or 0) > 0) or (kind == "RMC" and msg.status == "A")
        if valid and msg.latitude and msg.longitude:
            with self._lock:
                self._fix = {
                    "lat": round(float(msg.latitude), 6),
                    "lng": round(float(msg.longitude), 6),
                    "time": int(time.time() * 1000),
                    "source": "gps",
                }

    def get_location(self) -> dict | None:
        """Latest fix (with its own timestamp, so the dashboard can show its age),
        else the simulated location for development, else None."""
        with self._lock:
            if self._fix:
                return dict(self._fix)
        if self.cfg.sim_lat is not None and self.cfg.sim_lng is not None:
            return {"lat": self.cfg.sim_lat, "lng": self.cfg.sim_lng,
                    "time": int(time.time() * 1000), "source": "simulated"}
        return None

    def stop(self):
        self._stop.set()

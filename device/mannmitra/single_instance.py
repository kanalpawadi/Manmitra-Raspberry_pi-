"""Linux/Pi: only one MannMitra may run, because the TFT, panic button and mic are shared."""
from __future__ import annotations

import logging
import os
import signal
import time
from pathlib import Path

log = logging.getLogger(__name__)

OTHER_COMMANDS = {"check", "mics", "say", "link-guardian", "link-student", "setup-email"}


def is_companion(argv: list[str]) -> bool:
    """True for 'python -m mannmitra [run ...]', not for check/say/... or a shell that mentions it."""
    if not argv or "python" not in os.path.basename(argv[0]):
        return False
    for i in range(1, len(argv) - 1):
        if argv[i] == "-m" and argv[i + 1] == "mannmitra":
            return not OTHER_COMMANDS.intersection(argv[i + 2:])
    return False


def find_others(proc: Path = Path("/proc")) -> list[int]:
    pids = []
    for entry in proc.iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().decode("utf-8", "replace").rstrip("\0").split("\0")
        except OSError:  # process ended meanwhile
            continue
        if is_companion(argv):
            pids.append(int(entry.name))
    return pids


def _signal(pids: list[int], sig) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            log.error("Another MannMitra (process %d) belongs to a different user; stop it with: sudo kill -9 %d",
                      pid, pid)


def stop_others(wait_seconds: float = 5.0) -> None:
    if not Path("/proc/self/cmdline").exists():  # Windows / macOS development
        return
    others = find_others()
    if not others:
        return
    log.info("Stopping the MannMitra copy that is already running: %s", others)
    _signal(others, signal.SIGTERM)
    deadline = time.time() + wait_seconds
    while time.time() < deadline and find_others():
        time.sleep(0.2)
    left = [pid for pid in find_others() if pid in others]
    if left:
        _signal(left, signal.SIGKILL)
        time.sleep(0.5)

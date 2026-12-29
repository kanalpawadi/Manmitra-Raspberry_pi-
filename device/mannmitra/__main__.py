"""Command line entry point.

  python -m mannmitra                       run the companion (mode from .env)
  python -m mannmitra run --mode text       chat by typing (no mic needed)
  python -m mannmitra check                 test Groq key, mic, voice output, Firebase
  python -m mannmitra mics                  list microphones
  python -m mannmitra say "नमस्कार" --lang mr  speak a sentence
  python -m mannmitra link-guardian EMAIL   link a dashboard account to this device
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading

from . import config


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "urllib3", "numba", "google", "cachecontrol"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def cmd_run(cfg, args) -> int:
    from .assistant import MannMitra
    from .display import FaceDisplay, NullDisplay, SPIFaceDisplay

    if args.mode:
        cfg.trigger_mode = args.mode
    if cfg.trigger_mode not in ("wakeword", "keyboard", "text"):
        print(f"Unknown TRIGGER_MODE '{cfg.trigger_mode}' (use wakeword, keyboard or text)")
        return 2
    if args.fullscreen:
        cfg.fullscreen = True

    stop = threading.Event()
    # Set before pygame starts: SDL otherwise takes over SIGTERM and "pkill" would be ignored.
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    from .single_instance import stop_others

    stop_others()
    use_display = cfg.display_enabled and not args.no_display
    if not use_display:
        display = NullDisplay()
    elif cfg.display_type == "ili9341":
        display = SPIFaceDisplay(cfg)
    else:
        display = FaceDisplay(cfg)

    app = MannMitra(cfg, display, use_cloud=not args.no_cloud)

    def worker():
        try:
            app.run(stop)
        except Exception:
            logging.getLogger("mannmitra").exception("Assistant crashed")
        finally:
            stop.set()

    threading.Thread(target=worker, daemon=True, name="assistant").start()
    try:
        display.run(stop)  # pygame needs the main thread
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    return 0


def cmd_check(cfg, args) -> int:
    ok = True
    print("== Groq ==")
    if not cfg.groq_api_key:
        print("  ✗ GROQ_API_KEY missing in .env")
        ok = False
    else:
        try:
            from groq import Groq

            models = {m.id for m in Groq(api_key=cfg.groq_api_key).models.list().data}
            for name in (cfg.llm_model, cfg.stt_model):
                mark = "✓" if name in models else "✗ (not found; pick another from console.groq.com/docs/models)"
                ok &= name in models
                print(f"  {mark} {name}")
        except Exception as exc:
            print(f"  ✗ {exc}")
            ok = False

    print("== Microphone ==")
    try:
        import sounddevice as sd

        dev = sd.query_devices(cfg.mic_device, "input")
        print(f"  ✓ {dev['name']}")
    except Exception as exc:
        print(f"  ✗ {exc}  (needed for wakeword/keyboard modes; text mode works without)")

    print("== Voice output ==")
    from .tts import Speaker

    sp = Speaker(cfg)
    for lang in ("en", "hi", "mr"):
        path = sp.synthesize({"en": "Hello", "hi": "नमस्ते", "mr": "नमस्कार"}[lang], lang, cache=True)
        print(f"  {'✓' if path else '✗'} {lang} ({cfg.voices[lang]})")
        ok &= path is not None

    print("== Firebase ==")
    from .cloud import Cloud

    cloud = Cloud(cfg, on_event=lambda *_: None)
    if cloud.enabled:
        try:
            from firebase_admin import db

            guardian = db.reference(f"devices/{cfg.device_id}/guardianUid").get()
            print("  ✓ connected")
            print(f"  {'✓ guardian linked' if guardian else '! no guardian linked yet (use link-guardian)'}")
        except Exception as exc:
            print(f"  ✗ {exc}")
            ok = False
    else:
        print("  - not configured (optional while developing)")

    print("== GPS ==")
    print(f"  {'port ' + cfg.gps_port if cfg.gps_port else '- GPS_PORT not set'}"
          f"{' / simulated location set' if cfg.sim_lat is not None else ''}")
    print("\nAll required checks passed." if ok else "\nSome checks failed (see above).")
    return 0 if ok else 1


def cmd_mics(cfg, args) -> int:
    from .audio_io import list_microphones

    print(list_microphones())
    return 0


def cmd_say(cfg, args) -> int:
    from .tts import Speaker

    Speaker(cfg).say(args.text, args.lang)
    return 0


def cmd_link(cfg, args) -> int:
    from .cloud import Cloud

    uid = Cloud(cfg, on_event=lambda *_: None).link_guardian(args.email)
    print(f"Linked guardian {args.email} (uid {uid}) to device {cfg.device_id}")
    return 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Devanagari in the Windows console

    parser = argparse.ArgumentParser(prog="mannmitra", description="MannMitra student companion")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="run the companion (default)")
    run.add_argument("--mode", choices=["wakeword", "keyboard", "text"])
    run.add_argument("--no-display", action="store_true")
    run.add_argument("--no-cloud", action="store_true")
    run.add_argument("--fullscreen", action="store_true")

    sub.add_parser("check", help="check API keys, mic, voices and Firebase")
    sub.add_parser("mics", help="list audio input devices")
    say = sub.add_parser("say", help="speak a sentence")
    say.add_argument("text")
    say.add_argument("--lang", default="en", choices=["en", "hi", "mr"])
    link = sub.add_parser("link-guardian", help="link a dashboard account to this device")
    link.add_argument("email")

    parser.set_defaults(mode=None, no_display=False, no_cloud=False, fullscreen=False)
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    cfg = config.load()

    if args.command in (None, "run"):
        return cmd_run(cfg, args)
    return {"check": cmd_check, "mics": cmd_mics, "say": cmd_say, "link-guardian": cmd_link}[args.command](cfg, args)


if __name__ == "__main__":
    sys.exit(main())

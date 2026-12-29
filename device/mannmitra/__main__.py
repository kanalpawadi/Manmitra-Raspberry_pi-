"""Command line entry point.

  python -m mannmitra                       run the companion (mode from .env)
  python -m mannmitra run --mode text       chat by typing (no mic needed)
  python -m mannmitra check                 test Groq key, mic, voice output, Firebase
  python -m mannmitra mics                  list microphones
  python -m mannmitra say "नमस्कार" --lang mr  speak a sentence
  python -m mannmitra link-guardian EMAIL   link a dashboard account to this device
  python -m mannmitra link-student EMAIL    let this account's phone send its location (share.html)
  python -m mannmitra setup-email           set up email alerts (Gmail) and send a test email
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

    crashed = threading.Event()

    def worker():
        try:
            app.run(stop)
        except Exception:
            logging.getLogger("mannmitra").exception("Assistant crashed")
            crashed.set()
        finally:
            stop.set()

    threading.Thread(target=worker, daemon=True, name="assistant").start()
    try:
        display.run(stop)  # pygame needs the main thread
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    return 1 if crashed.is_set() else 0  # 1: the service starts it again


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

    print("== Email alerts ==")
    from .email_alert import EmailAlert

    mail = EmailAlert(cfg)
    if mail.enabled:
        try:
            mail.check_login()
            print(f"  ✓ ready, {len(mail.recipients)} recipient(s)")
        except Exception as exc:
            print(f"  ✗ {type(exc).__name__}: run  python -m mannmitra setup-email")
            ok = False
    else:
        print("  - not set up (optional): run  python -m mannmitra setup-email")

    print("== GPS ==")
    print(f"  {'port ' + cfg.gps_port if cfg.gps_port else '- GPS_PORT not set'}"
          f"{' / simulated location set' if cfg.sim_lat is not None else ''}")
    phone = cloud.phone_location(wait_seconds=10)
    if phone:
        import time

        print(f"  ✓ phone location, {max(0, round((time.time() * 1000 - phone['time']) / 60000))} min old")
    else:
        print("  - no phone location (open share.html on the student's phone; see link-student)")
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


def cmd_link_student(cfg, args) -> int:
    from firebase_admin import auth

    from .cloud import Cloud

    page = f"{cfg.dashboard_url.rstrip('/')}/share.html"
    try:
        Cloud(cfg, on_event=lambda *_: None).link_student(args.email)
    except auth.UserNotFoundError:
        print(f"No account for {args.email} yet. Open {page} on the student's phone, create it, then run this again.")
        return 1
    print(f"Linked. Open {page} on the student's phone, sign in as {args.email} and tap 'Share my location'.")
    return 0


def cmd_setup_email(cfg, args) -> int:
    import getpass
    import os
    import re
    import smtplib

    from dotenv import set_key

    from .email_alert import EmailAlert

    print("Email alerts use a Gmail App Password (16 letters), not your normal password.\n"
          "Create one at https://myaccount.google.com/apppasswords (2-Step Verification must be on).\n")
    cfg.alert_email_from = input("Gmail address to send from: ").strip()
    cfg.alert_email_app_password = getpass.getpass("App Password (stays hidden while you type or paste): ").replace(" ", "")
    cfg.alert_email_to = input("Trusted contact email(s), separated by commas: ").strip()

    mail = EmailAlert(cfg)
    bad = [a for a in [mail.sender, *mail.recipients] if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", a)]
    if not mail.enabled or bad:
        print(f"Not saved: {'check this address: ' + ', '.join(bad) if bad else 'all three answers are needed'}")
        return 1
    print("\nSending a test email...")
    try:
        mail.send_now(f"MannMitra test: email alerts for {cfg.student_name}",
                      f"This is only a test, nobody needs help.\n\nYou will get an email like this if "
                      f"{cfg.student_name} asks MannMitra for help.")
    except smtplib.SMTPAuthenticationError:
        print("✗ Google did not accept it. Use the App Password, and check it belongs to this Gmail address. Nothing saved.")
        return 1
    except Exception as exc:
        print(f"✗ Could not send ({exc}). Check the internet and try again. Nothing saved.")
        return 1

    env = config.ROOT_DIR / ".env"
    for key, value in (("ALERT_EMAIL_FROM", cfg.alert_email_from),
                       ("ALERT_EMAIL_APP_PASSWORD", cfg.alert_email_app_password),
                       ("ALERT_EMAIL_TO", cfg.alert_email_to)):
        set_key(str(env), key, value)
    os.chmod(env, 0o600)
    print("✓ Test email sent and settings saved. Ask the trusted contact to check Spam too.")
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

    student = sub.add_parser("link-student", help="use this account's phone as the location source")
    student.add_argument("email")
    sub.add_parser("setup-email", help="set up email alerts through Gmail and send a test")

    parser.set_defaults(mode=None, no_display=False, no_cloud=False, fullscreen=False)
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    cfg = config.load()

    if args.command in (None, "run"):
        return cmd_run(cfg, args)
    return {"check": cmd_check, "mics": cmd_mics, "say": cmd_say, "link-guardian": cmd_link,
            "link-student": cmd_link_student, "setup-email": cmd_setup_email}[args.command](cfg, args)


if __name__ == "__main__":
    sys.exit(main())

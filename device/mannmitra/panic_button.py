"""Physical panic button on a GPIO pin (Raspberry Pi only).

Wiring: one leg of a push button to the GPIO pin (BCM numbering), the other leg to GND.
The internal pull-up is used, so no resistor is needed. Hold for 1 second to send an alert,
which avoids accidental presses.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def start_panic_button(pin: int | None, on_panic):
    if pin is None:
        return None
    try:
        from gpiozero import Button

        button = Button(pin, pull_up=True, bounce_time=0.1, hold_time=1.0)
        button.when_held = on_panic
        log.info("Panic button ready on GPIO%d (hold 1 s)", pin)
        return button
    except Exception as exc:
        log.warning("Panic button not available (%s). Type !panic to test instead.", exc)
        return None

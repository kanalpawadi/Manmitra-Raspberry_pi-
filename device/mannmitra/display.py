"""Animated face for the TFT screen, drawn with pygame (no image files needed).

pygame must run in the main thread, so FaceDisplay.run() owns the main loop while the
assistant logic runs in a worker thread and calls set() to change the face.
"""
from __future__ import annotations

import logging
import math
import os
import random
import threading
import time

log = logging.getLogger(__name__)

EXPRESSIONS = ("neutral", "listening", "thinking", "happy", "sad", "caring", "excited", "worried", "alert", "sleep")

# Each mood has its own colour and background so it is easy to tell apart on a small screen.
MOOD_COLOR = {"happy": (255, 214, 70), "excited": (255, 150, 50), "sad": (100, 150, 255),
              "caring": (255, 150, 190), "worried": (195, 150, 255)}
MOOD_BG = {"happy": (52, 40, 6), "excited": (62, 24, 4), "sad": (6, 14, 56),
           "caring": (56, 12, 34), "worried": (36, 14, 60)}

BG = (14, 18, 32)
BG_ALERT = (90, 10, 18)
FACE = (110, 220, 255)
SOFT = (255, 150, 190)
TEAR = (120, 170, 255)
TEXT = (210, 220, 240)


class NullDisplay:
    """Used when there is no screen (headless / --no-display)."""

    def set(self, expression=None, caption=None, talking=None, online=None):
        pass

    def run(self, stop_event: threading.Event):
        while not stop_event.is_set():
            time.sleep(0.2)


class FaceDisplay:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self.expression = "neutral"
        self.mood = "neutral"        # last emotion shown; kept while listening and thinking
        self.caption = ""
        self.talking = False
        self.online: bool | None = None
        self.on_talk = None          # called when Space/Enter is pressed in the face window
        self.idle_caption = ""       # shown when there is no other caption
        self._changed_at = time.time()
        self._next_blink = time.time() + random.uniform(2.5, 5.0)

    # ---------- called from any thread ----------
    def set(self, expression=None, caption=None, talking=None, online=None):
        with self._lock:
            if expression is not None and expression in EXPRESSIONS and expression != self.expression:
                self.expression = expression
                self._changed_at = time.time()
            if expression in MOOD_COLOR or expression in ("neutral", "sleep"):
                self.mood = expression
            if caption is not None:
                self.caption = caption
            if talking is not None:
                self.talking = talking
            if online is not None:
                self.online = online

    # ---------- main thread ----------
    def run(self, stop_event: threading.Event):
        import pygame

        if os.name != "nt" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")  # Pi console without a desktop
        pygame.display.init()
        pygame.font.init()
        if self.cfg.fullscreen:
            screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
        else:
            screen = pygame.display.set_mode((self.cfg.display_width, self.cfg.display_height))
        pygame.display.set_caption("MannMitra")
        font = pygame.font.Font(None, max(20, screen.get_height() // 13))
        clock = pygame.time.Clock()

        while not stop_event.is_set():
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    stop_event.set()
                elif (event.type == pygame.KEYDOWN and self.on_talk
                      and event.key in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER)):
                    self.on_talk()
            self.draw(screen, font, time.time())
            pygame.display.flip()
            clock.tick(30)
        pygame.quit()

    # ---------- drawing ----------
    def draw(self, screen, font, now: float):
        self._draw(screen, font, now)

    def _draw(self, screen, font, now: float):
        import pygame

        with self._lock:
            expr, caption, talking, online = self.expression, self.caption, self.talking, self.online
            mood = self.mood
            if not caption and not talking and expr not in ("listening", "thinking", "alert"):
                caption = self.idle_caption
            since = now - self._changed_at

        W, H = screen.get_size()
        screen.fill(BG_ALERT if expr == "alert" else MOOD_BG.get(mood, BG))
        face = MOOD_COLOR.get(mood, FACE)

        ex, ey = W * 0.32, H * 0.40  # left eye centre
        ex2 = W * 0.68
        ew, eh = W * 0.13, H * 0.30
        mx, my = W * 0.5, H * 0.72  # mouth centre
        lw = max(5, W // 50)

        # blinking
        if now >= self._next_blink:
            if now >= self._next_blink + 0.15:
                self._next_blink = now + random.uniform(2.5, 5.5)
        blinking = self._next_blink <= now < self._next_blink + 0.15

        def eye_rect(cx, cy, w, h):
            return pygame.Rect(int(cx - w / 2), int(cy - h / 2), int(w), int(max(h, lw)))

        def round_eyes(w=ew, h=eh, dx=0.0, dy=0.0, color=face):
            if blinking:
                h = lw
            for cx in (ex, ex2):
                pygame.draw.rect(screen, color, eye_rect(cx + dx, ey + dy, w, h), border_radius=int(w / 2))

        def arc_eyes(color=face):  # ^ ^ smiling eyes
            for cx in (ex, ex2):
                r = pygame.Rect(int(cx - ew * 0.6), int(ey - eh * 0.25), int(ew * 1.2), int(eh * 0.6))
                pygame.draw.arc(screen, color, r, 0, math.pi, lw)

        def smile(width=0.30, depth=0.16, color=face):
            r = pygame.Rect(int(mx - W * width / 2), int(my - H * depth), int(W * width), int(H * depth * 2))
            pygame.draw.arc(screen, color, r, math.pi * 1.1, math.pi * 1.9, lw)

        def frown():
            r = pygame.Rect(int(mx - W * 0.12), int(my + H * 0.02), int(W * 0.24), int(H * 0.16))
            pygame.draw.arc(screen, face, r, math.pi * 0.15, math.pi * 0.85, lw)

        def flat_mouth():
            pygame.draw.line(screen, face, (mx - W * 0.08, my), (mx + W * 0.08, my), lw)

        def talking_mouth():
            open_h = H * 0.03 + H * 0.09 * abs(math.sin(now * 11)) * (0.6 + 0.4 * abs(math.sin(now * 3.7)))
            pygame.draw.ellipse(screen, face, pygame.Rect(int(mx - W * 0.07), int(my - open_h / 2),
                                                          int(W * 0.14), int(max(open_h, lw))))

        def heart(cx, cy, s, color=SOFT):
            pygame.draw.circle(screen, color, (int(cx - s / 2), int(cy)), int(s / 2))
            pygame.draw.circle(screen, color, (int(cx + s / 2), int(cy)), int(s / 2))
            pygame.draw.polygon(screen, color, [(cx - s, cy + s * 0.15), (cx + s, cy + s * 0.15), (cx, cy + s * 1.2)])

        def brow(rise):  # inner ends raised: sad / worried look
            top = ey - eh * 0.45
            pygame.draw.line(screen, face, (ex - ew * 0.7, top), (ex + ew * 0.6, top - eh * rise), lw)
            pygame.draw.line(screen, face, (ex2 + ew * 0.7, top), (ex2 - ew * 0.6, top - eh * rise), lw)

        # ----- eyes ----- (while listening, the student's mood stays visible)
        eyes = mood if expr == "listening" and mood in MOOD_COLOR else expr
        if eyes == "happy":
            arc_eyes()
            for cx in (ex - ew * 0.5, ex2 + ew * 0.5):  # rosy cheeks
                pygame.draw.circle(screen, (255, 130, 130), (int(cx), int(ey + eh * 0.75)), int(ew * 0.32))
        elif eyes == "excited":
            round_eyes(w=ew * 1.35, h=eh * 1.15)
            for cx in (ex, ex2):  # sparkles
                pygame.draw.circle(screen, (255, 255, 255), (int(cx + ew * 0.25), int(ey - eh * 0.25)), int(ew * 0.2))
        elif eyes == "caring":
            round_eyes(h=eh * 0.8)
            s = W * 0.045 * (1 + 0.15 * math.sin(now * 5))  # beating heart
            heart(W * 0.5, H * 0.14, s)
        elif eyes == "sad":
            round_eyes(h=eh * 0.6, dy=eh * 0.15)
            brow(rise=0.28)
            for cx, delay in ((ex, 0.0), (ex2, 0.6)):  # tears
                fall = ((now + delay) * 0.7) % 1.0
                pygame.draw.circle(screen, TEAR, (int(cx), int(ey + eh * 0.55 + fall * H * 0.28)), max(6, W // 40))
        elif eyes == "worried":
            shake = W * 0.006 * math.sin(now * 14)
            round_eyes(w=ew * 0.8, h=eh * 0.8, dx=shake, dy=eh * 0.08)
            brow(rise=0.2)
            drop_y = H * 0.2 + ((now * 0.4) % 1.0) * H * 0.12  # sweat drop
            pygame.draw.circle(screen, TEAR, (int(W * 0.87), int(drop_y)), max(6, W // 40))
            pygame.draw.polygon(screen, TEAR, [(W * 0.87 - W / 42, drop_y - 2), (W * 0.87 + W / 42, drop_y - 2),
                                               (W * 0.87, drop_y - H * 0.08)])
        elif eyes == "thinking":
            round_eyes(w=ew * 0.85, h=eh * 0.8, dx=W * 0.03, dy=-H * 0.06)
        elif eyes == "listening":
            pulse = 1.0 + 0.06 * math.sin(now * 6)
            round_eyes(w=ew * 1.05 * pulse, h=eh * 1.05 * pulse)
        elif eyes == "alert":
            for cx in (ex, ex2):
                pygame.draw.circle(screen, (255, 230, 230), (int(cx), int(ey)), int(ew * 0.55), lw)
                pygame.draw.circle(screen, (255, 230, 230), (int(cx), int(ey)), int(ew * 0.18))
        elif eyes == "sleep":
            for cx in (ex, ex2):
                pygame.draw.line(screen, face, (cx - ew / 2, ey), (cx + ew / 2, ey), lw)
            z = font.render("z z", True, face)
            screen.blit(z, (int(ex2 + ew), int(ey - eh * 0.8 - (since * 8) % 20)))
        else:
            round_eyes()

        # ----- mouth -----
        if talking:
            talking_mouth()
        elif expr == "excited":
            pygame.draw.circle(screen, face, (int(mx), int(my - H * 0.04)), int(W * 0.1),
                               draw_bottom_left=True, draw_bottom_right=True)
        elif expr == "happy":
            smile(width=0.34)
        elif expr == "caring":
            smile(width=0.20, depth=0.09)
        elif expr == "sad":
            frown()
        elif expr == "worried":
            points = [(mx + W * 0.02 * k, my + H * 0.02 * (-1) ** k) for k in range(-5, 6)]
            pygame.draw.lines(screen, face, False, points, lw)
        elif expr == "thinking":
            for i in range(3):
                on = int(now * 3) % 4 > i
                pygame.draw.circle(screen, face if on else (50, 70, 90),
                                   (int(mx - W * 0.06 + i * W * 0.06), int(my)), max(4, W // 60))
        elif expr == "alert":
            pygame.draw.ellipse(screen, (255, 230, 230),
                                pygame.Rect(int(mx - W * 0.05), int(my - H * 0.05), int(W * 0.1), int(H * 0.1)), lw)
        elif expr == "listening":
            for i, k in enumerate((0.5, 1.0, 0.7, 1.0, 0.5)):  # little sound-wave bars
                h = H * 0.08 * k * (0.5 + 0.5 * abs(math.sin(now * 8 + i)))
                x = mx - W * 0.08 + i * W * 0.04
                pygame.draw.line(screen, face, (x, my - h), (x, my + h), lw)
        elif expr != "sleep":
            flat_mouth()

        # ----- status -----
        if online is not None:
            pygame.draw.circle(screen, (60, 210, 110) if online else (230, 70, 70),
                               (W - 14, 14), max(5, W // 80))
        if caption:
            img = font.render(caption, True, TEXT)
            screen.blit(img, (int((W - img.get_width()) / 2), int(H - img.get_height() - 8)))


class SPIFaceDisplay(FaceDisplay):
    """Same animated face, drawn off-screen with pygame and pushed to a small SPI TFT
    (ILI9341, 240x320) through Adafruit's rgb_display library, like a normal Pi TFT project.
    No desktop window is needed, so it also works when started over SSH or at boot.

    Wiring (BCM numbers, set in .env): CS=TFT_CS_PIN, DC=TFT_DC_PIN, RESET=TFT_RST_PIN,
    plus SPI0 MOSI (GPIO10), SCLK (GPIO11), VCC 3.3V, GND, LED (backlight) to 3.3V.
    """

    FPS = 12

    def __init__(self, cfg, tft=None):
        super().__init__(cfg)
        self._tft = tft  # injectable for tests

    def _size(self) -> tuple[int, int]:
        landscape = self.cfg.tft_rotation in (90, 270)
        return (320, 240) if landscape else (240, 320)

    def _open_tft(self):
        import board
        import digitalio
        import adafruit_rgb_display.ili9341 as ili9341

        def pin(n):
            return digitalio.DigitalInOut(getattr(board, f"D{n}"))

        return ili9341.ILI9341(
            board.SPI(),
            cs=pin(self.cfg.tft_cs_pin),
            dc=pin(self.cfg.tft_dc_pin),
            rst=pin(self.cfg.tft_rst_pin),
            baudrate=self.cfg.tft_baudrate,
            width=240,
            height=320,
            rotation=self.cfg.tft_rotation,
        )

    def render_frame(self, surface, font, now: float):
        """Draw one face frame and return it as a PIL image sized for the TFT."""
        import pygame
        from PIL import Image

        self.draw(surface, font, now)
        return Image.frombytes("RGB", surface.get_size(), pygame.image.tobytes(surface, "RGB"))

    def run(self, stop_event: threading.Event):
        import pygame

        pygame.font.init()
        try:
            tft = self._tft or self._open_tft()
        except Exception as exc:  # wiring, SPI off or library missing: keep talking without a face
            log.error("TFT screen not available (%s): continuing without the face", exc)
            NullDisplay().run(stop_event)
            return
        log.info("TFT screen ready")
        w, h = self._size()
        surface = pygame.Surface((w, h))
        font = pygame.font.Font(None, max(18, h // 11))
        frame_time = 1.0 / self.FPS
        try:
            while not stop_event.is_set():
                start = time.time()
                tft.image(self.render_frame(surface, font, start))
                time.sleep(max(0.0, frame_time - (time.time() - start)))
        finally:
            try:
                tft.fill(0)
            except Exception:
                pass

"""Animated face for the TFT screen, drawn with pygame (no image files needed).

pygame must run in the main thread, so FaceDisplay.run() owns the main loop while the
assistant logic runs in a worker thread and calls set() to change the face.
"""
from __future__ import annotations

import math
import os
import random
import threading
import time

EXPRESSIONS = ("neutral", "listening", "thinking", "happy", "sad", "caring", "excited", "alert", "sleep")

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
        import pygame

        with self._lock:
            expr, caption, talking, online = self.expression, self.caption, self.talking, self.online
            if not caption and not talking and expr not in ("listening", "thinking", "alert"):
                caption = self.idle_caption
            since = now - self._changed_at

        W, H = screen.get_size()
        screen.fill(BG_ALERT if expr == "alert" else BG)

        ex, ey = W * 0.32, H * 0.40  # left eye centre
        ex2 = W * 0.68
        ew, eh = W * 0.13, H * 0.30
        mx, my = W * 0.5, H * 0.72  # mouth centre
        lw = max(4, W // 80)

        # blinking
        if now >= self._next_blink:
            if now >= self._next_blink + 0.15:
                self._next_blink = now + random.uniform(2.5, 5.5)
        blinking = self._next_blink <= now < self._next_blink + 0.15

        def eye_rect(cx, cy, w, h):
            return pygame.Rect(int(cx - w / 2), int(cy - h / 2), int(w), int(max(h, lw)))

        def round_eyes(w=ew, h=eh, dx=0.0, dy=0.0, color=FACE):
            if blinking:
                h = lw
            for cx in (ex, ex2):
                pygame.draw.rect(screen, color, eye_rect(cx + dx, ey + dy, w, h), border_radius=int(w / 2))

        def arc_eyes(color=FACE):  # ^ ^ smiling eyes
            for cx in (ex, ex2):
                r = pygame.Rect(int(cx - ew * 0.6), int(ey - eh * 0.25), int(ew * 1.2), int(eh * 0.6))
                pygame.draw.arc(screen, color, r, 0, math.pi, lw)

        def smile(width=0.30, depth=0.16, color=FACE):
            r = pygame.Rect(int(mx - W * width / 2), int(my - H * depth), int(W * width), int(H * depth * 2))
            pygame.draw.arc(screen, color, r, math.pi * 1.1, math.pi * 1.9, lw)

        def frown():
            r = pygame.Rect(int(mx - W * 0.12), int(my + H * 0.02), int(W * 0.24), int(H * 0.16))
            pygame.draw.arc(screen, FACE, r, math.pi * 0.15, math.pi * 0.85, lw)

        def flat_mouth():
            pygame.draw.line(screen, FACE, (mx - W * 0.08, my), (mx + W * 0.08, my), lw)

        def talking_mouth():
            open_h = H * 0.03 + H * 0.09 * abs(math.sin(now * 11)) * (0.6 + 0.4 * abs(math.sin(now * 3.7)))
            pygame.draw.ellipse(screen, FACE, pygame.Rect(int(mx - W * 0.07), int(my - open_h / 2),
                                                          int(W * 0.14), int(max(open_h, lw))))

        def heart(cx, cy, s, color=SOFT):
            pygame.draw.circle(screen, color, (int(cx - s / 2), int(cy)), int(s / 2))
            pygame.draw.circle(screen, color, (int(cx + s / 2), int(cy)), int(s / 2))
            pygame.draw.polygon(screen, color, [(cx - s, cy + s * 0.15), (cx + s, cy + s * 0.15), (cx, cy + s * 1.2)])

        # ----- eyes -----
        if expr == "happy" or expr == "caring":
            arc_eyes()
        elif expr == "excited":
            round_eyes(w=ew * 1.15, h=eh * 1.1)
            for cx in (ex, ex2):  # sparkles
                pygame.draw.circle(screen, BG, (int(cx + ew * 0.2), int(ey - eh * 0.2)), int(ew * 0.12))
        elif expr == "sad":
            round_eyes(h=eh * 0.55, dy=eh * 0.15)
            pygame.draw.line(screen, FACE, (ex - ew * 0.6, ey - eh * 0.25), (ex + ew * 0.5, ey - eh * 0.45), lw)
            pygame.draw.line(screen, FACE, (ex2 + ew * 0.6, ey - eh * 0.25), (ex2 - ew * 0.5, ey - eh * 0.45), lw)
            tear_y = ey + eh * 0.3 + (since * 40) % (H * 0.25)
            pygame.draw.circle(screen, TEAR, (int(ex - ew * 0.2), int(tear_y)), max(4, W // 70))
        elif expr == "thinking":
            round_eyes(w=ew * 0.85, h=eh * 0.8, dx=W * 0.03, dy=-H * 0.06)
        elif expr == "listening":
            pulse = 1.0 + 0.06 * math.sin(now * 6)
            round_eyes(w=ew * 1.05 * pulse, h=eh * 1.05 * pulse)
        elif expr == "alert":
            for cx in (ex, ex2):
                pygame.draw.circle(screen, (255, 230, 230), (int(cx), int(ey)), int(ew * 0.55), lw)
                pygame.draw.circle(screen, (255, 230, 230), (int(cx), int(ey)), int(ew * 0.18))
        elif expr == "sleep":
            for cx in (ex, ex2):
                pygame.draw.line(screen, FACE, (cx - ew / 2, ey), (cx + ew / 2, ey), lw)
            z = font.render("z z", True, FACE)
            screen.blit(z, (int(ex2 + ew), int(ey - eh * 0.8 - (since * 8) % 20)))
        else:
            round_eyes()

        # ----- mouth -----
        if talking:
            talking_mouth()
        elif expr in ("happy", "excited"):
            smile(width=0.34 if expr == "excited" else 0.30)
        elif expr == "caring":
            smile(width=0.22, depth=0.10)
            heart(W * 0.85, H * 0.18 + 4 * math.sin(now * 3), W * 0.035)
        elif expr == "sad":
            frown()
        elif expr == "thinking":
            for i in range(3):
                on = int(now * 3) % 4 > i
                pygame.draw.circle(screen, FACE if on else (50, 70, 90),
                                   (int(mx - W * 0.06 + i * W * 0.06), int(my)), max(4, W // 60))
        elif expr == "alert":
            pygame.draw.ellipse(screen, (255, 230, 230),
                                pygame.Rect(int(mx - W * 0.05), int(my - H * 0.05), int(W * 0.1), int(H * 0.1)), lw)
        elif expr == "listening":
            for i, k in enumerate((0.5, 1.0, 0.7, 1.0, 0.5)):  # little sound-wave bars
                h = H * 0.08 * k * (0.5 + 0.5 * abs(math.sin(now * 8 + i)))
                x = mx - W * 0.08 + i * W * 0.04
                pygame.draw.line(screen, FACE, (x, my - h), (x, my + h), lw)
        elif expr != "sleep":
            flat_mouth()

        # ----- status -----
        if online is not None:
            pygame.draw.circle(screen, (60, 210, 110) if online else (230, 70, 70),
                               (W - 14, 14), max(5, W // 80))
        if caption:
            img = font.render(caption, True, TEXT)
            screen.blit(img, (int((W - img.get_width()) / 2), int(H - img.get_height() - 8)))

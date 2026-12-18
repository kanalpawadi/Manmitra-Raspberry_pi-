"""Text-to-speech (edge-tts, gTTS fallback) and audio playback via pygame.mixer."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from pathlib import Path

log = logging.getLogger(__name__)


class Speaker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cache_dir = cfg.data_dir / "tts_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.audio_ok = False
        try:
            import pygame

            pygame.mixer.init()
            self.audio_ok = True
        except Exception as exc:
            log.warning("No audio output available, replies will be printed only: %s", exc)

    # ---------- synthesis ----------
    def _edge(self, text: str, lang: str, path: Path) -> None:
        import edge_tts

        voice = self.cfg.voices.get(lang, self.cfg.voice_en)
        asyncio.run(edge_tts.Communicate(text, voice).save(str(path)))

    def _gtts(self, text: str, lang: str, path: Path) -> None:
        from gtts import gTTS

        gTTS(text=text, lang=lang if lang in {"en", "hi", "mr"} else "en", tld="co.in").save(str(path))

    def synthesize(self, text: str, lang: str, cache: bool = False) -> Path | None:
        """Fixed phrases are cached; conversation replies go to one temp file that is
        overwritten each time, so no conversation is kept on disk."""
        if cache:
            key = hashlib.sha1(f"{lang}|{self.cfg.tts_engine}|{text}".encode()).hexdigest()[:16]
            path = self.cache_dir / f"{key}.mp3"
            if path.exists() and path.stat().st_size > 0:
                return path
        else:
            path = self.cfg.data_dir / "_reply.mp3"
            path.unlink(missing_ok=True)
        engines = [self._edge, self._gtts] if self.cfg.tts_engine == "edge" else [self._gtts, self._edge]
        for engine in engines:
            try:
                engine(text, lang, path)
                if path.exists() and path.stat().st_size > 0:
                    return path
            except Exception as exc:
                log.warning("TTS engine %s failed: %s", engine.__name__, exc)
        return None

    # ---------- playback ----------
    def say(self, text: str, lang: str, on_start=None, on_end=None, cache: bool = False) -> None:
        print(f"\nMannMitra: {text}\n", flush=True)
        path = self.synthesize(text, lang, cache) if self.audio_ok else None
        if on_start:
            on_start()
        try:
            if path is not None:
                import pygame

                pygame.mixer.music.load(str(path))
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    time.sleep(0.05)
                pygame.mixer.music.unload()
            else:
                time.sleep(min(4.0, 0.06 * len(text)))  # let the face "talk" briefly
        finally:
            if on_end:
                on_end()
        if cache:
            self._trim_cache()

    def _trim_cache(self, keep: int = 200) -> None:
        files = sorted(self.cache_dir.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
        for old in files[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass

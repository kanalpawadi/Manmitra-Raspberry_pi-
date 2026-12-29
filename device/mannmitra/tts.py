"""Text-to-speech (edge-tts, gTTS fallback) and audio playback via pygame.mixer."""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger(__name__)


def split_for_speech(text: str, first_max: int = 80, rest_min: int = 80) -> list[str]:
    """Split a reply so the first, short piece can be spoken while the rest is still being made."""
    parts = [p for p in re.split(r"(?<=[.!?।])\s+", text.strip()) if p]
    if not parts:
        return []
    if len(parts[0]) > first_max:  # long first sentence: break at a natural pause
        cut = (re.search(r"^.{25,%d}?[,;:–—](?=\s)" % first_max, parts[0], re.S)
               or re.search(r"^.{25,%d}(?=\s(?:and|or|but|because|unless|when|if|so|that|"
                            r"और|लेकिन|क्योंकि|आणि|पण|कारण)\s)" % first_max, parts[0], re.S))
        if cut:
            parts[0:1] = [cut.group(0), parts[0][cut.end():].strip()]
    chunks = [parts[0]]
    for part in parts[1:]:
        if len(chunks) > 1 and len(chunks[-1]) < rest_min:
            chunks[-1] += " " + part
        else:
            chunks.append(part)
    return chunks


def trim_silence(mp3: bytes, keep_seconds: float = 0.2) -> bytes:
    """The online voices add up to a second of silence at the end: cut it. Returns WAV bytes."""
    import numpy as np
    import soundfile as sf

    audio, rate = sf.read(io.BytesIO(mp3), dtype="float32", always_2d=True)
    loud = np.flatnonzero(np.abs(audio).max(axis=1) > 0.01)
    if len(loud):
        audio = audio[max(0, loud[0] - int(0.03 * rate)):loud[-1] + int(keep_seconds * rate)]
    out = io.BytesIO()
    sf.write(out, audio, rate, format="WAV", subtype="PCM_16")
    return out.getvalue()


class Speaker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cache_dir = cfg.data_dir / "tts_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="tts")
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

    def _speech_bytes(self, text: str, lang: str) -> bytes | None:
        """Voice for one piece of a reply, kept in memory only (conversations are never saved)."""
        def edge() -> bytes:
            import edge_tts

            async def collect():
                voice = self.cfg.voices.get(lang, self.cfg.voice_en)
                return b"".join([c["data"] async for c in edge_tts.Communicate(text, voice).stream()
                                 if c["type"] == "audio"])
            return asyncio.run(collect())

        def google() -> bytes:
            from gtts import gTTS

            out = io.BytesIO()
            gTTS(text=text, lang=lang if lang in {"en", "hi", "mr"} else "en", tld="co.in").write_to_fp(out)
            return out.getvalue()

        for engine in ([edge, google] if self.cfg.tts_engine == "edge" else [google, edge]):
            try:
                data = engine()
                if data:
                    return data
            except Exception as exc:
                log.warning("TTS engine %s failed: %s", engine.__name__, exc)
        return None

    # ---------- playback ----------
    def _play(self, data: bytes) -> None:
        import pygame

        try:
            data = trim_silence(data)
        except Exception as exc:
            log.debug("Could not trim silence: %s", exc)
        channel = pygame.mixer.Sound(file=io.BytesIO(data)).play()
        while channel is not None and channel.get_busy():
            time.sleep(0.02)

    def say(self, text: str, lang: str, on_start=None, on_end=None, cache: bool = False) -> None:
        print(f"\nMannMitra: {text}\n", flush=True)
        jobs = []
        if self.audio_ok and cache:
            path = self.synthesize(text, lang, cache=True)
            if path is not None:
                jobs = [path.read_bytes]
        elif self.audio_ok:
            # All pieces are made at the same time; playback starts when the first one is ready.
            jobs = [self._pool.submit(self._speech_bytes, part, lang).result for part in split_for_speech(text)]
        started = False
        try:
            for job in jobs:
                data = job()
                if not data:
                    continue
                if not started and on_start:
                    on_start()
                started = True
                self._play(data)
            if not started:
                if on_start:
                    on_start()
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

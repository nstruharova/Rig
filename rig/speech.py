"""Narration audio, spoken by the machine that is already here.

macOS `say` is offline, deterministic, needs no key and no network -- which
matters, because a build that phones out is a build that cannot run on a plane
and cannot be trusted with an unpublished manual. Where `say` is missing, Rig
falls back to silence of an estimated length and tells you so.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .model import Manual

DEFAULT_VOICE = "Samantha"
WORDS_PER_MINUTE = 165
MIN_STEP_SECONDS = 3.2
TAIL_SECONDS = 1.1


@dataclass
class Voice:
    name: str = DEFAULT_VOICE
    rate: int = WORDS_PER_MINUTE


def available() -> bool:
    return bool(shutil.which("say"))


def list_voices() -> list[str]:
    if not available():
        return []
    r = subprocess.run(["say", "-v", "?"], capture_output=True, text=True)
    return [ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()]


def estimate(text: str) -> float:
    return max(MIN_STEP_SECONDS, 60.0 * len(text.split()) / WORDS_PER_MINUTE + TAIL_SECONDS)


def duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def synthesize(text: str, dest: Path, voice: Voice) -> tuple[Path | None, float]:
    """Write a 44.1k mono wav. Returns (path or None, duration in seconds)."""
    if not text.strip() or not available():
        return None, estimate(text)
    dest.parent.mkdir(parents=True, exist_ok=True)
    aiff = dest.with_suffix(".aiff")
    cmd = ["say", "-v", voice.name, "-r", str(voice.rate), "-o", str(aiff),
           "--data-format=LEF32@22050", text]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not aiff.exists():
        return None, estimate(text)
    conv = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(aiff),
         "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", str(dest)],
        capture_output=True, text=True)
    aiff.unlink(missing_ok=True)
    if conv.returncode != 0 or not dest.exists():
        return None, estimate(text)
    return dest, duration(dest) + TAIL_SECONDS


def voice_over(manual: Manual, out_dir: Path, voice: Voice | None = None,
               pace: float = 1.0) -> Manual:
    """Synthesize every step's narration and set its duration."""
    voice = voice or Voice()
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    if not available():
        manual.warnings.append("`say` not found; the video will have no narration")
    for s in manual.steps:
        path, dur = synthesize(s.narration, audio_dir / f"step_{s.index:03d}.wav", voice)
        s.audio = str(path) if path else None
        s.duration = round(max(MIN_STEP_SECONDS, dur) * pace, 3)
    return manual

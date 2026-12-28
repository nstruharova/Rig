"""Render segments to an MP4.

Each step is encoded as its own short clip and the clips are concatenated. A
single monolithic filtergraph is faster to write and miserable to debug: when
step 14 of 30 fails you want to look at step 14, not at a 400-character filter
string. Segments also make a re-render of one changed step cheap.

The pan applies to the artwork layer only. The chrome -- title, step number,
caption, progress bar -- is overlaid afterwards and does not move, because text
that drifts with a Ken Burns push reads as an accident.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .theme import Theme


class FFmpegMissing(RuntimeError):
    pass


def require_ffmpeg() -> None:
    if not shutil.which("ffmpeg"):
        raise FFmpegMissing(
            "ffmpeg is not on PATH. Install it with `brew install ffmpeg`, or "
            "pass --no-video to build just the player.")


@dataclass
class Segment:
    duration: float
    title: str
    stage: Path | None = None    # the layer that pans
    chrome: Path | None = None   # the static overlay (RGBA, stage punched out)
    still: Path | None = None    # a full-frame image instead of stage+chrome
    audio: Path | None = None
    push_in: bool = True


def _hex(rgb: tuple) -> str:
    return "0x%02x%02x%02x" % rgb


def _run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-6:])
        raise RuntimeError(f"ffmpeg failed:\n{' '.join(cmd[:9])} …\n{tail}")


def _encode(seg: Segment, out: Path, theme: Theme) -> Path:
    W, H, fps = theme.width, theme.height, theme.fps
    frames = max(2, round(seg.duration * fps))
    cmd = ["ffmpeg", "-y", "-v", "error"]
    filters: list[str] = []

    if seg.still is not None:
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{seg.duration:.3f}",
                "-i", str(seg.still)]
        filters.append(f"[0:v]scale={W}:{H},format=yuv420p[v]")
        next_in = 1
    else:
        sx, sy, sw, sh = theme.stage
        z = (f"1+{theme.zoom}*on/{frames}" if seg.push_in
             else f"{1 + theme.zoom}-{theme.zoom}*on/{frames}")
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{seg.duration:.3f}",
                "-i", str(seg.stage),
                "-loop", "1", "-framerate", str(fps), "-t", f"{seg.duration:.3f}",
                "-i", str(seg.chrome)]
        filters += [
            # zoompan centres the crop on the frame; feeding it 2x art keeps the
            # downscale sharp and hides zoompan's integer-step jitter.
            f"[0:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={sw}x{sh}:fps={fps}[pan]",
            f"color=c={_hex(theme.bg)}:s={W}x{H}:r={fps}[bg]",
            f"[bg][pan]overlay={sx}:{sy}:shortest=1[base]",
            f"[base][1:v]overlay=0:0:shortest=1,format=yuv420p[v]",
        ]
        next_in = 2

    if seg.audio and Path(seg.audio).exists():
        cmd += ["-i", str(seg.audio)]
        filters.append(
            f"[{next_in}:a]aresample=44100,apad,atrim=0:{seg.duration:.3f},"
            f"asetpts=N/SR/TB[a]")
    else:
        cmd += ["-f", "lavfi", "-t", f"{seg.duration:.3f}",
                "-i", "anullsrc=r=44100:cl=mono"]
        filters.append(f"[{next_in}:a]atrim=0:{seg.duration:.3f},asetpts=N/SR/TB[a]")

    cmd += ["-filter_complex", ";".join(filters),
            "-map", "[v]", "-map", "[a]", "-t", f"{seg.duration:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "19",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-g", str(fps * 2), "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
            "-movflags", "+faststart", str(out)]
    _run(cmd)
    return out


# MP4 has no metadata-only place to put chapters: ffmpeg writes them as a real
# `text` track, linked from the video track by a `tref chap` reference and
# flagged disabled. So a chaptered MP4 always reports three streams, and that
# third one is the chapters -- it cannot be mapped away without losing them.
# Every desktop player handles it; anything that does not wants `compat()`.
def _chapters(segments: list[Segment]) -> str:
    lines = [";FFMETADATA1"]
    t = 0.0
    for s in segments:
        start = round(t * 1000)
        t += s.duration
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={start}",
                  f"END={round(t * 1000)}",
                  "title=" + s.title.replace("\\", "\\\\").replace("=", "\\=")
                  .replace(";", "\;").replace("#", "\\#").replace("\n", " ")]
    return "\n".join(lines) + "\n"


def render(segments: list[Segment], out: Path, theme: Theme,
           workdir: Path | None = None, progress=None) -> Path:
    """Encode every segment, concatenate, and stamp chapter marks."""
    require_ffmpeg()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = workdir or out.parent / ".segments"
    work.mkdir(parents=True, exist_ok=True)

    parts = []
    for i, seg in enumerate(segments):
        dest = work / f"seg_{i:03d}.mp4"
        _encode(seg, dest, theme)
        parts.append(dest)
        if progress:
            progress(i + 1, len(segments), seg.title)

    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    joined = work / "joined.mp4"
    try:
        _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
              "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(joined)])
    except RuntimeError:
        # Stream copy can refuse on parameter drift; re-encoding always works.
        _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
              "-i", str(listing), "-c:v", "libx264", "-crf", "19", "-preset", "medium",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(joined)])

    meta = work / "chapters.txt"
    meta.write_text(_chapters(segments), encoding="utf-8")
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-i", str(meta),
          # Map the real streams by hand rather than relying on ffmpeg's
          # default selection across two inputs.
          "-map", "0:v:0", "-map", "0:a:0",
          "-map_metadata", "1", "-map_chapters", "1", "-c", "copy",
          "-movflags", "+faststart", str(out)])
    return out


def compat(video: Path, out: Path, height: int = 720) -> Path:
    """A deliberately unambitious second encode.

    Rig's main output is 1080p High profile with a chapter track, which every
    desktop player handles and some lightweight preview panes, phone clients and
    upload pipelines do not. This is the version to hand to something that
    refused the first one: half the pixels, Main profile, two audio channels, and
    no chapter track at all -- the chapter track is the only unusual thing in an
    otherwise ordinary MP4, so it is the first thing to drop.
    """
    require_ffmpeg()
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(video),
          "-map", "0:v:0", "-map", "0:a:0", "-map_chapters", "-1",
          "-vf", f"scale=-2:{height}",
          "-c:v", "libx264", "-profile:v", "main", "-level", "4.0",
          "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p",
          "-g", "60", "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "44100",
          "-movflags", "+faststart", str(out)])
    return out


def poster(video: Path, out: Path, at: float = 1.0) -> Path | None:
    try:
        _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", str(video),
              "-frames:v", "1", str(out)])
        return out
    except RuntimeError:
        return None

"""The pipeline: a manual in, a video and a player out.

parse -> narrate -> speak -> compose -> encode. Each stage is a module that
knows nothing about the next one; this file is the only place that knows the
order.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import narrate, speech
from .adapters import parse as parse_manual
from .adapters.base import Options
from .model import Manual
from .render import frames, player as player_mod, video as video_mod
from .render.theme import Theme

CARD_MIN = 3.0


@dataclass
class BuildResult:
    manual: Manual
    steps_json: Path
    video: Path | None = None
    compat: Path | None = None
    poster: Path | None = None
    player: Path | None = None


def _card_durations(text: str, audio: Path | None) -> float:
    return max(CARD_MIN, speech.duration(audio) + 1.0 if audio else speech.estimate(text))


def build(
    src: Path,
    out_dir: Path,
    opts: Options | None = None,
    theme: Theme | None = None,
    voice: speech.Voice | None = None,
    want_video: bool = True,
    want_player: bool = True,
    want_audio: bool = True,
    want_compat: bool = False,
    pace: float = 1.0,
    progress=None,
) -> BuildResult:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = opts or Options(out_dir=out_dir)
    opts.out_dir = out_dir
    theme = theme or Theme()
    voice = voice or speech.Voice()

    def say(msg: str) -> None:
        if progress:
            progress(msg)

    say(f"reading {src.name}")
    manual = parse_manual(src, opts)
    if not manual.steps:
        raise ValueError(f"{src.name}: no steps found. Run `rig proof` to see "
                         f"what the segmenter is looking at.")
    narrate.annotate(manual)

    if want_audio:
        say(f"narrating {len(manual.steps)} steps")
        speech.voice_over(manual, out_dir, voice, pace)
    else:
        for s in manual.steps:
            s.duration = round(speech.estimate(s.narration) * pace, 3)

    steps_json = manual.write_json(out_dir / "steps.json")

    result = BuildResult(manual=manual, steps_json=steps_json)

    if want_video:
        say("composing frames")
        work = out_dir / ".work"
        work.mkdir(parents=True, exist_ok=True)
        segments: list[video_mod.Segment] = []

        open_text = narrate.opening(manual)
        open_audio, _ = (speech.synthesize(open_text, out_dir / "audio" / "intro.wav", voice)
                         if want_audio else (None, 0.0))
        segments.append(video_mod.Segment(
            duration=_card_durations(open_text, open_audio),
            title=manual.title,
            still=frames.card_image(
                manual, theme, work / "card_open.png", manual.title,
                f"{len(manual.steps)} steps"
                + (f" · {len(manual.parts)} parts" if manual.parts else ""),
                [f"{p.label}" + (f"   ×{p.qty}" if p.qty else "") for p in manual.parts]),
            audio=open_audio))

        for i, step in enumerate(manual.steps):
            segments.append(video_mod.Segment(
                duration=step.duration,
                title=step.title or f"Step {step.index}",
                stage=frames.stage_image(step, theme, work / f"stage_{step.index:03d}.png"),
                chrome=frames.chrome_image(manual, step, theme,
                                           work / f"chrome_{step.index:03d}.png"),
                audio=Path(step.audio) if step.audio else None,
                push_in=(i % 2 == 0)))

        close_text = narrate.closing(manual)
        close_audio, _ = (speech.synthesize(close_text, out_dir / "audio" / "outro.wav", voice)
                          if want_audio else (None, 0.0))
        segments.append(video_mod.Segment(
            duration=_card_durations(close_text, close_audio),
            title="Done",
            still=frames.card_image(manual, theme, work / "card_close.png",
                                    "Done", manual.title),
            audio=close_audio))

        say(f"encoding {len(segments)} segments")
        result.video = video_mod.render(
            segments, out_dir / "video.mp4", theme, workdir=work / "segments",
            progress=(lambda i, n, t: say(f"  segment {i}/{n}  {t}")) if progress else None)
        result.poster = video_mod.poster(result.video, out_dir / "poster.jpg",
                                         at=segments[0].duration + 0.5)
        if want_compat:
            say("encoding a compatibility copy")
            result.compat = video_mod.compat(result.video, out_dir / "video-compat.mp4")
        # Step start times, so the player can seek to a chapter.
        t = segments[0].duration
        for step in manual.steps:
            step.start = round(t, 3)
            t += step.duration
        manual.write_json(steps_json)

    if want_player:
        say("writing player")
        result.player = player_mod.write(
            manual, out_dir / "player.html",
            video=result.video.name if result.video else None,
            poster=result.poster.name if result.poster else None,
            theme=theme)
    return result

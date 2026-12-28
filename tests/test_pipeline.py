"""End to end, including ffmpeg. Slower than the rest; still worth running."""
import json
import shutil
import subprocess

import pytest

from rig.build import build
from rig.adapters.base import Options
from rig.cli import main

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def probe(path, *args):
    return subprocess.run(["ffprobe", "-v", "error", *args, str(path)],
                          capture_output=True, text=True).stdout


@needs_ffmpeg
def test_build_makes_a_playable_video_with_chapters(samples, tmp_path):
    out = tmp_path / "build"
    r = build(samples / "flatpack.pdf", out, Options(out_dir=out),
              want_audio=False, pace=0.35)
    assert r.video.exists() and r.player.exists() and r.steps_json.exists()

    chapters = json.loads(probe(r.video, "-print_format", "json", "-show_chapters"))["chapters"]
    # One per step, plus the title card and the closing card.
    assert len(chapters) == len(r.manual.steps) + 2
    assert chapters[1]["tags"]["title"] == "Step 1"
    assert [float(c["start_time"]) for c in chapters] == sorted(
        float(c["start_time"]) for c in chapters)

    streams = probe(r.video, "-select_streams", "v", "-show_entries",
                    "stream=width,height", "-of", "csv=p=0").strip()
    assert streams.startswith("1920,1080")
    assert float(probe(r.video, "-show_entries", "format=duration",
                       "-of", "csv=p=0").strip()) > 5


@needs_ffmpeg
def test_step_start_times_match_the_chapters(samples, tmp_path):
    out = tmp_path / "b2"
    r = build(samples / "flatpack.pdf", out, Options(out_dir=out),
              want_audio=False, pace=0.35)
    chapters = json.loads(probe(r.video, "-print_format", "json", "-show_chapters"))["chapters"]
    for step, chapter in zip(r.manual.steps, chapters[1:]):
        assert step.start == pytest.approx(float(chapter["start_time"]), abs=0.05), \
            "the player would seek to the wrong step"


def test_build_without_video_still_writes_a_player(samples, tmp_path):
    out = tmp_path / "p"
    r = build(samples / "flatpack.pdf", out, Options(out_dir=out),
              want_video=False, want_audio=False)
    assert r.video is None and r.player.exists()
    assert "<video" not in r.player.read_text()


def test_steps_json_is_reloadable(samples, tmp_path):
    from rig.model import Manual
    out = tmp_path / "j"
    r = build(samples / "flatpack.pdf", out, Options(out_dir=out),
              want_video=False, want_audio=False)
    back = Manual.from_json(r.steps_json.read_text())
    assert len(back.steps) == len(r.manual.steps)
    assert back.title == r.manual.title


def test_cli_steps_lists_every_step(samples, capsys):
    assert main(["steps", str(samples / "flatpack.pdf"), "-o", "/tmp/rig-test"]) == 0
    out = capsys.readouterr().out
    assert "8 steps" in out
    assert out.count("Step ") >= 8


def test_cli_proof_writes_an_overlay_per_page(samples, tmp_path, capsys):
    assert main(["proof", str(samples / "flatpack.pdf"), "-o", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("proof_page*.png"))) == 5
    assert "confidence" in capsys.readouterr().out


def test_cli_reports_a_bad_input_without_a_traceback(tmp_path, capsys):
    bad = tmp_path / "empty.md"
    bad.write_text("# nothing here\n")
    assert main(["steps", str(bad), "-o", str(tmp_path)]) == 1
    assert "rig:" in capsys.readouterr().err


@needs_ffmpeg
def test_the_only_extra_stream_is_the_chapter_track(samples, tmp_path):
    """A chaptered MP4 has three streams -- ffmpeg stores chapters as a text
    track. Video and audio must come first, and nothing else may appear."""
    out = tmp_path / "streams"
    r = build(samples / "flatpack.pdf", out, Options(out_dir=out),
              want_audio=False, pace=0.35)
    kinds = probe(r.video, "-show_entries", "stream=codec_type",
                  "-of", "csv=p=0").split()
    assert kinds[:2] == ["video", "audio"], kinds
    assert kinds[2:] in ([], ["data"]), kinds


@needs_ffmpeg
def test_compat_encode_drops_the_chapter_track(samples, tmp_path):
    out = tmp_path / "compat"
    r = build(samples / "flatpack.pdf", out, Options(out_dir=out),
              want_audio=False, want_compat=True, pace=0.35)
    assert r.compat and r.compat.exists()
    assert "Main" in probe(r.compat, "-show_entries", "stream=profile", "-of", "csv=p=0")
    assert probe(r.compat, "-show_chapters", "-of", "csv=p=0").strip() == ""
    assert r.compat.stat().st_size < r.video.stat().st_size

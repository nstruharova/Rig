"""`rig` on the command line."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import narrate, speech
from .adapters import parse as parse_manual, pick
from .adapters.base import Options
from .render.theme import Theme


def _opts(a) -> Options:
    return Options(dpi=a.dpi, ocr=not a.no_ocr, fetch_remote=a.fetch_remote,
                   languages=a.lang.split(",") if a.lang else None,
                   out_dir=Path(a.out))


def _theme(a) -> Theme:
    t = Theme()
    if a.fps:
        t.fps = a.fps
    if a.size:
        w, h = a.size.lower().split("x")
        t.width, t.height = int(w), int(h)
    return t


def cmd_steps(a) -> int:
    manual = narrate.annotate(parse_manual(Path(a.input), _opts(a)))
    if a.json:
        print(manual.to_json())
        return 0
    print(f"{manual.title}   [{manual.adapter}]  {len(manual.steps)} steps, "
          f"{len(manual.parts)} parts, {manual.pages} page(s)")
    if manual.parts:
        print("\nParts")
        for p in manual.parts:
            print(f"  {p.label}" + (f"   x{p.qty}" if p.qty else ""))
    print("\nSteps")
    for s in manual.steps:
        src = f"p{s.source.page + 1}" if s.source and s.source.page is not None else "-"
        flag = " ⚠" if s.confidence < 0.5 else ""
        print(f"  {s.index:>3}. [{src}] {s.title or '(diagram)'}{flag}")
        print(f"       {s.narration}")
    for w in manual.warnings:
        print(f"\n⚠  {w}", file=sys.stderr)
    return 0


def cmd_proof(a) -> int:
    """Draw the detected panels over each page. The only honest way to check."""
    import cv2
    from .adapters.images import ImagesAdapter, page_files
    from .vision.deskew import deskew
    from .vision.panels import detect_panels, draw_proof

    src = Path(a.input)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    adapter = pick(src)
    pages: list[tuple[str, "any"]] = []

    if adapter.__name__ == "PdfAdapter":
        import fitz
        from .adapters.pdf import PdfAdapter
        doc = fitz.open(str(src))
        for pno in range(len(doc)):
            pages.append((f"page{pno + 1:03d}", PdfAdapter._render(doc[pno], a.dpi)))
        doc.close()
    elif adapter.__name__ == "ImagesAdapter":
        for pno, f in enumerate(page_files(src)):
            img = cv2.imread(str(f))
            if img is not None:
                pages.append((f"{pno + 1:03d}_{f.stem}", deskew(img)[0]))
    else:
        print("proof only applies to PDFs and page images; a web page has no "
              "layout to segment.", file=sys.stderr)
        return 2

    worst = 1.0
    for name, img in pages:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        boxes, conf = detect_panels(gray, a.min_area, a.max_panels)
        worst = min(worst, conf)
        dest = out_dir / f"proof_{name}.png"
        cv2.imwrite(str(dest), draw_proof(img, boxes))
        mark = "⚠" if conf < 0.5 else " "
        print(f"{mark} {name}: {len(boxes)} panel(s)  confidence {conf}  -> {dest}")
    if worst < 0.5:
        print("\nSome pages segmented poorly. Try --dpi 200, or --min-area to "
              "change what counts as a panel.", file=sys.stderr)
    return 0


def cmd_build(a) -> int:
    from .build import build

    start = time.time()
    verbose = not a.quiet

    def progress(msg: str) -> None:
        if verbose:
            print(f"  {msg}", flush=True)

    voice = speech.Voice(name=a.voice, rate=a.rate)
    result = build(
        Path(a.input), Path(a.out), _opts(a), _theme(a), voice,
        want_video=not a.no_video, want_player=not a.no_player,
        want_audio=not a.silent, want_compat=a.compat, pace=a.pace,
        progress=progress if verbose else None)

    m = result.manual
    total = sum(s.duration for s in m.steps)
    print(f"\n{m.title} — {len(m.steps)} steps, {total / 60:.1f} min of steps, "
          f"built in {time.time() - start:.1f}s")
    for path, label in ((result.video, "video "), (result.compat, "compat"),
                        (result.player, "player"), (result.steps_json, "steps ")):
        if path:
            print(f"  {label}  {path}")
    for w in m.warnings:
        print(f"  ⚠  {w}")
    return 0


def cmd_voices(a) -> int:
    vs = speech.list_voices()
    print("\n".join(vs) if vs else "no `say` on this machine; renders will be silent")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="rig",
        description="Turn a written or diagrammed manual into a narrated video "
                    "and a step-by-step player.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, out_default):
        sp.add_argument("input", help="PDF, HTML/Markdown file, or a folder of page images")
        sp.add_argument("-o", "--out", default=out_default, help="output directory")
        sp.add_argument("--dpi", type=int, default=150, help="page raster resolution")
        sp.add_argument("--no-ocr", action="store_true", help="never OCR, even without a text layer")
        sp.add_argument("--fetch-remote", action="store_true",
                        help="download images a web document links to (off by default)")
        sp.add_argument("--lang", default=None, help="OCR languages, e.g. en-GB,nl-NL")

    sp = sub.add_parser("steps", help="show the steps Rig found, and say nothing else")
    common(sp, "out")
    sp.add_argument("--json", action="store_true", help="emit the full Manual as JSON")
    sp.set_defaults(func=cmd_steps)

    sp = sub.add_parser("proof", help="overlay detected panels on each page, to check them")
    common(sp, "out/proof")
    sp.add_argument("--min-area", type=float, default=0.006,
                    help="smallest panel, as a fraction of the page")
    sp.add_argument("--max-panels", type=int, default=40)
    sp.set_defaults(func=cmd_proof)

    sp = sub.add_parser("build", help="render the video and the player")
    common(sp, "out")
    sp.add_argument("--voice", default=speech.DEFAULT_VOICE, help="a `say` voice name")
    sp.add_argument("--rate", type=int, default=speech.WORDS_PER_MINUTE)
    sp.add_argument("--pace", type=float, default=1.0,
                    help="stretch every step's on-screen time by this factor")
    sp.add_argument("--fps", type=int, default=0)
    sp.add_argument("--size", default=None, help="frame size, e.g. 1920x1080")
    sp.add_argument("--silent", action="store_true", help="skip narration audio")
    sp.add_argument("--compat", action="store_true",
                    help="also write video-compat.mp4: 720p, Main profile, no "
                         "chapter track, for players that refuse the main file")
    sp.add_argument("--no-video", action="store_true", help="player only")
    sp.add_argument("--no-player", action="store_true", help="video only")
    sp.add_argument("-q", "--quiet", action="store_true")
    sp.set_defaults(func=cmd_build)

    sp = sub.add_parser("voices", help="list the narration voices available")
    sp.set_defaults(func=cmd_voices)

    a = p.parse_args(argv)
    try:
        return a.func(a)
    except (ValueError, RuntimeError) as e:
        print(f"rig: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

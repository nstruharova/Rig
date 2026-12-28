"""Optional text recognition, used only when a source carries no text layer.

Order of preference:

1. macOS Vision, through a small Swift helper compiled on first use. Xcode's
   toolchain is already on this machine and Vision is already on every Mac, so
   this costs no install and never leaves the laptop.
2. `pytesseract`, if the user has it.
3. Nothing -- steps keep their images and lose only their words.

Nothing in Rig requires OCR. It enriches narration; it never gates a render.

Two modes, because they want opposite settings. `page` reads blocks of prose
with language correction on. `glyph` reads a single isolated character -- a step
badge, a part letter -- with correction off, because correcting "B" against a
dictionary is how "B" becomes nothing at all.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_SWIFT = r'''
import Foundation
import Vision
import AppKit

// usage: visionocr <page|glyph> [--langs a,b] <image>...
var args = Array(CommandLine.arguments.dropFirst())
guard !args.isEmpty else { exit(2) }
let mode = args.removeFirst()
var langs: [String] = []
if args.first == "--langs" {
    args.removeFirst()
    langs = args.removeFirst().split(separator: ",").map(String.init)
}

for (i, path) in args.enumerated() {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        continue
    }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = (mode == "page")
    req.minimumTextHeight = 0.01
    if !langs.isEmpty { req.recognitionLanguages = langs }
    guard (try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])) != nil
    else { continue }
    for obs in (req.results ?? []) {
        guard let top = obs.topCandidates(1).first else { continue }
        let b = obs.boundingBox   // normalized, origin bottom-left
        print(String(format: "%d\t%.5f\t%.5f\t%.5f\t%.5f\t%.3f\t%@", i,
                     b.origin.x, 1 - b.origin.y - b.size.height,
                     b.size.width, b.size.height, top.confidence, top.string))
    }
}
'''

_CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "rig"


def _helper() -> Path | None:
    """Compile (once, cached by source hash) and return the Vision helper."""
    if os.uname().sysname != "Darwin":
        return None
    swiftc = shutil.which("swiftc")
    if not swiftc:
        try:
            swiftc = subprocess.run(["xcrun", "-f", "swiftc"], capture_output=True,
                                    text=True, timeout=30).stdout.strip() or None
        except Exception:
            return None
    if not swiftc:
        return None
    binary = _CACHE / f"visionocr-{hashlib.sha256(_SWIFT.encode()).hexdigest()[:12]}"
    if binary.exists():
        return binary
    _CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "visionocr.swift"
        src.write_text(_SWIFT)
        r = subprocess.run([swiftc, "-O", "-o", str(binary), str(src)],
                           capture_output=True, text=True)
        if r.returncode != 0 or not binary.exists():
            return None
    return binary


def available() -> str | None:
    if _helper():
        return "vision"
    try:
        import pytesseract  # noqa: F401
        if shutil.which("tesseract"):
            return "tesseract"
    except Exception:
        pass
    return None


def _tesseract(paths: list[Path]) -> list[list[dict]]:
    try:
        import pytesseract
        from PIL import Image
    except Exception:
        return [[] for _ in paths]
    out = []
    for p in paths:
        try:
            im = Image.open(p)
            W, H = im.size
            d = pytesseract.image_to_data(im, output_type=pytesseract.Output.DICT)
        except Exception:
            out.append([])
            continue
        rows = []
        for i, t in enumerate(d["text"]):
            if t.strip():
                rows.append({"text": t, "conf": max(0.0, float(d["conf"][i]) / 100),
                             "box": (d["left"][i] / W, d["top"][i] / H,
                                     d["width"][i] / W, d["height"][i] / H)})
        out.append(rows)
    return out


def read_batch(paths: list[str | Path], mode: str = "page",
               languages: list[str] | None = None) -> list[list[dict]]:
    """Recognize several images in one process. Returns one list per input.

    Each row: {text, conf, box=(x, y, w, h) normalized to its own image}.
    """
    paths = [Path(p) for p in paths]
    if not paths:
        return []
    h = _helper()
    if not h:
        return _tesseract(paths)
    cmd = [str(h), mode]
    if languages:
        cmd += ["--langs", ",".join(languages)]
    cmd += [str(p) for p in paths]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=30 + 8 * len(paths))
    except Exception:
        return [[] for _ in paths]
    out: list[list[dict]] = [[] for _ in paths]
    for line in r.stdout.splitlines():
        f = line.split("\t")
        if len(f) < 7:
            continue
        try:
            i = int(f[0])
            x, y, w, bh, conf = (float(v) for v in f[1:6])
        except ValueError:
            continue
        if 0 <= i < len(out):
            out[i].append({"text": f[6], "conf": conf, "box": (x, y, w, bh)})
    return out


def read_text(image_path: str | Path, languages: list[str] | None = None) -> list[dict]:
    """Recognized lines for one image."""
    return read_batch([image_path], "page", languages)[0]

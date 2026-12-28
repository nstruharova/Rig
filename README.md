# Rig

A manual goes in. A narrated video, a player you can hold, and a 3D model of
the build come out.

![The Follow camera: one shot per fastening, always from behind the tool](media/follow-camera.gif)

*Step 1 of an IKEA MALM bed. The camera takes one shot per screw, stands behind
the spanner, and holds dead still while each screw goes in.*

Rig is two halves. The first reads a manual — a flat-pack PDF, a written how-to,
or photos of a paper one — finds the steps, narrates them, and renders a 1080p
MP4 with chapter marks plus a single-file HTML player. The second builds the
assembly in 3D and plays it back in a viewer whose camera films the work the way
a person would watch it.

```bash
rig build manual.pdf -o out/      # video + player
open out/player.html
```

## The assembly viewer

Two real IKEA manuals are modelled: the MALM low bed frame (10 steps, 91
components) and the PAX wardrobe frame (24 steps, 120 components). Every
component the hardware list counts is there, including the screws and the parts
lying loose on the floor with nothing joined to them yet.

```bash
.venv/bin/python -m rig.render.viewer3d out/malm3d malm   # one HTML file
.venv/bin/python tools/render3d.py out/malm3d/build.mp4   # the whole build
.venv/bin/python tools/follow_demo.py out/demo.mp4 --steps 4
```

The scene is a pure function of one number. Step *s* occupies T in [s, s+1), and
every part's pose is interpolated from its keys at that T — so scrubbing
backwards un-screws a screw, and the same T always gives the same frame. The
viewer plays the whole build or narrows the timeline to a single step; speed
runs from a quarter to double; **Follow** (key `f`) hands the camera to the rule
below.

Whole builds, rendered offline: [MALM](media/malm-build.mp4) ·
[PAX](media/pax-build.mp4) · [the nailing step, with the Follow camera](media/follow-nailing.mp4)

![Every step of the MALM build](media/malm-steps.png)

## How the camera decides where to stand

A camera that drifts while you are trying to see a screw go in is useless, and
one that frames the whole bed makes a nail four pixels wide. So the viewer cuts
each step into shots — one per fastening — and every shot obeys one rule:

- **The work is dead centre**, and the shot frames where a part *lands*, not the
  space it travels through. A leg parked a metre away is still a fitting.
- **The camera stands behind the fastener**, so it is driven away from the lens,
  never towards it. This is a hard constraint: it is applied before the
  visibility search, so it beats getting a clearer view from in front.
- **45° above the work** — below it for anything fitted from underneath, which
  means lying on the floor looking up at the screws under a bed.
- **It must actually see the work.** A ray from the eye to every part in the
  shot is tested against every other part at several moments of the shot. If a
  board is in the way the camera swings round the tool side, and if that fails
  it steps closer — keeping 45° and moving in beats staying put and tilting.
- **Dead still while anything is being fitted.** Fastenings run back to back, so
  there is no spare time to move in: the *build itself pauses* for a fifth of a
  second to a second while the camera travels, in a straight line, and the next
  screw only starts once it has arrived.

Across both builds that comes to 78 shots for the MALM and 123 for the PAX,
every one of them behind the work, none of them with the work occluded, and 70
and 117 of them at exactly 45°. The rest bend only where 45° is provably
blocked — a carrier flange overhanging its own screws, for instance.

Steps are also re-timed so they run **one piece of work at a time** — a
component, then the fasteners that fix it, then the next component, rather than
placing both brackets and then screwing both. That is how IKEA's own callouts
draw it, and it stops the camera crossing the build and coming back.

## Install

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
brew install ffmpeg
```

ffmpeg is the only non-Python dependency. Narration uses macOS `say`; OCR uses
macOS Vision through a small Swift helper Rig compiles on first use. Nothing
here calls out to a network or an API — a manual you have not published yet
stays on your laptop, and the whole thing works on a plane.


## What it reads

| Input | How steps are found |
|---|---|
| Flat-pack PDF — numbered panels, little text | Panel segmentation on a page raster; the text layer supplies badges and part letters |
| A PDF that is mostly prose | Numbered headings in the text; images are the embedded rasters nearest each heading |
| HTML or Markdown | An ordered list, else `Step N` headings, else the subheadings under "Instructions" |
| A folder of page photos or scans | Deskew, then panel segmentation, then OCR for text and step badges |

The strategy is chosen from the file's contents — words per page, not the
extension. `rig steps manual.pdf` prints what it decided, and nothing else.


## What it writes

```
out/
  video.mp4      1080p, narrated, one chapter per step
  player.html    one file: video, step grid, parts list, keyboard nav
  steps.json     the parsed manual, including each step's start time
  panels/        every cropped panel, as rendered into the video
```

The player and the video are generated from the same `Manual` object, so they
cannot disagree about what step four says.

If a player refuses `video.mp4`, build with `--compat` as well. A chaptered MP4
always carries three streams — ffmpeg stores chapters as a `text` track linked
from the video track, and there is no metadata-only place to put them in MP4.
Desktop players all handle it; some preview panes, phone clients and upload
pipelines do not. `--compat` writes a second file at 720p, Main profile, with no
chapter track at all.

One deployment note: clicking a step seeks the video, and seeking needs a server
that answers HTTP **Range** requests. Every real static host does. Python's
`http.server` — the obvious thing to reach for — does not, and the symptom is a
player where the step list updates but the video never moves. Open the file
directly, or serve it with something that supports ranges.


## Check the segmentation first

Finding panels is the part that fails, and it fails quietly — a manual that
segments badly still produces a perfectly smooth video of the wrong things. So
look before you render:

```bash
rig proof manual.pdf -o out/proof/
```

That writes one image per page with every detected panel boxed and numbered, and
prints a confidence per page. If the boxes are right, the video will be right.
If they are not, `--dpi 200` and `--min-area` are the two knobs worth turning.


## How it works

```
adapters/    input -> Manual        (pdf, web, images)
vision/      panels, deskew, badges  (the part that can be wrong)
narrate.py   Step -> a line of speech
speech.py    macOS `say` -> wav + real durations
render/      Manual -> mp4, Manual -> html
build.py     the only file that knows the order
```

Adapters never import renderers and renderers never import adapters; a test
asserts it. Everything meets in `rig/model.py`.

**Panels are found by recursive XY-cut** — split the page at the widest band of
whitespace that runs clear across it, then split each half the same way. Manuals
suit this: panels are separated by real gutters, while a step badge and its
artwork are not separated by anything that crosses the panel. The first
implementation merged dilated ink blobs instead and reliably tore step badges off
their own panels.

The one free parameter — how wide a gutter has to be — is swept rather than
tuned, and the partition is scored on how *uniform* the resulting panels are.
Manuals lay panels out on a grid, so a cut that yields six similar rectangles is
almost certainly right and one that yields a big rectangle plus a stray badge is
almost certainly wrong.

**Narration is templated, never generated.** Every word is either from the source
document or from a fixed template. A model that paraphrases an instruction is a
model that can invent a step, and the failure mode is somebody's shelf on the
floor. What that buys the wordless manuals is small but real: a panel that prints
"A" and "B" means nothing alone, but the parts page says A is a side panel, so
the step can be read aloud as *"Step two of eight. You need the side panel and
the top panel."*

**The pan applies to artwork only.** Chrome — title, step number, caption,
progress bar — is a separate layer overlaid after the zoom. Text that drifts
with a Ken Burns push reads as an accident.


## What is automatic, and what is not

Worth being plain about, because the two halves of Rig do not meet yet:

- **Finding the steps in a manual is automatic.** Segmentation, numbering,
  narration, the video and the player all come from the file you feed it.
- **The 3D models are not.** `malm_low_bed()` and `pax_wardrobe()` are
  hand-written — 364 and 357 lines — built by reading the drawings. Nothing
  infers geometry from the PDF. Of `rig/model3d.py`'s 1,283 lines, 56% is those
  two manuals and 44% is machinery a third would reuse.

[docs/declarative-sketch.md](docs/declarative-sketch.md) works out what it would
take to make that half data instead of code, and what that still would not
solve.

## Known limits

- **Scanned step numbers are mostly unreadable.** Vision returns a correct answer
  for roughly a third of isolated badge digits and refuses the rest — it is built
  for lines of words, and one character inside a circle is not that. Rig prepares
  the glyph carefully (rasterized from its own connected component, so the
  surrounding ring is never drawn at all), which lifts it from nothing to a
  third; no further tuning got it to reliable. So scanned manuals are numbered by
  *reading order*, and the badges that do come back are used to check that
  numbering — including catching a manual whose printed steps start at 4. If the
  badges disagree with each other, Rig says so instead of guessing.
- **Set-solid numerals need a second reader.** Vision refuses a large, crisp,
  vector-rendered "1" or "9" as firmly as it refuses a small one. So Rig also
  matches the isolated glyph against digits rendered in a few weights and takes
  the better answer. Template matching reads numerals Vision rejects and
  misreads faces it has no template for; between them the MALM manual gives 9
  of its 10 printed numbers. As with scans, position decides the numbering and
  the digits only corroborate.
- **Callouts are supported but not inferred.** `Step.callout` is drawn if set;
  nothing yet works out which region of a panel is new this step.
- **Web documents need their steps marked up as steps.** An ordered list or
  numbered headings. A wall of prose is refused with a message saying so, rather
  than sliced arbitrarily.
- **Remote images are not downloaded** unless you pass `--fetch-remote`.


## A real manual

`rig steps` on a real IKEA manual (MALM low bed frame, AA-75286-15, 12 pages):
ten steps, matching the numbers printed on the pages.

That file broke two assumptions the synthetic fixture never tested:

1. **It has no text layer.** Every step number, part number and quantity is
   vector outlines — the PDF's text is four words, and two of them are the
   article code. So the badge-reading path that leans on the text layer had
   nothing to read, and an earlier warning promised OCR that the PDF path never
   actually ran.
2. **Its steps have no gutter between them.** Two steps share a page with their
   artwork nearly touching, so whitespace segmentation returned one panel for
   two steps — correctly flagged at 0.6 confidence, and still wrong.

Both are handled now by a third PDF strategy, `_parse_numbered_diagram`: cut the
page at its step numerals instead of at its whitespace. Finding those numerals
needed `rig/vision/digits.py`, because the general recognizer refuses them —
see below.


## The fixtures are synthetic, and that is a problem

`samples/` is generated by `tools/`, including a "scan" made by degrading the
vector PDF — rotated, JPEG-crushed, noisy, unevenly lit. It is a proxy. Real
paper has shadows, a gutter curve, a thumb in the corner and a staple. Real
flat-pack PDFs have vector quirks no generator thinks to emit.

Run `rig proof` against a real manual before trusting any of this. That is the
only evidence that counts.


## Commands

```bash
rig steps  manual.pdf              # what Rig found, and nothing else
rig proof  manual.pdf -o proof/    # detected panels, drawn on the pages
rig build  manual.pdf -o out/      # video + player
rig voices                         # narration voices available
```

Useful flags: `--dpi`, `--voice`, `--rate`, `--pace`, `--silent`, `--no-video`,
`--no-player`, `--fetch-remote`, `--lang en-GB,nl-NL`.

The 3D half has no CLI yet; it is driven by module and script:

```bash
.venv/bin/python -m rig.render.viewer3d out/pax3d pax     # viewer page
.venv/bin/python -m rig.render.viewer3d out/pax3d-share pax --no-drawings
.venv/bin/python tools/render3d.py --pax out/pax3d/build.mp4
.venv/bin/python tools/follow_demo.py out/demo.mp4 --steps 19 --pax
```

The viewer normally shows the manual's own drawing for the current step beside
the model, to compare the two. `--no-drawings` leaves that panel out, so the
page is entirely Rig's own output and carries nobody else's artwork.

## The manuals

Rig is modelled on two IKEA manuals, of the kind IKEA publishes for the people
who own the furniture. **Neither manual is in this repository** — the PDFs and
the cropped step drawings are left out, and every image and video here is Rig's
own render. IKEA, MALM and PAX are trademarks of Inter IKEA Systems B.V., used
only to say which manuals were modelled. This project is not affiliated with,
authorised by or endorsed by IKEA.

## Tests

```bash
.venv/bin/python -m pytest        # 126 tests
```

The viewer's maths is written once and run twice: `tests/test_viewer3d.py`
extracts the pose block out of `viewer3d.js`, runs it in node, and compares it
against the Python that mirrors it — poses, geometry, picking, the camera. The
camera rules above are tests too: that every shot is behind its fastener, that
the line of sight is clear, that the tilt only leaves 45° when 45° is provably
impossible, and that the camera is piecewise constant rather than drifting.
`tests/test_pax.py` sweeps the whole build for boards passing through each
other, which is how the first PAX layout was caught coming out mirrored.

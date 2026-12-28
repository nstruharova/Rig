"""Write the interactive assembly viewer: one HTML page, no build step, no network.

The page is generated from the model -- never edited by hand. The last version
was a file under `out/` patched with regular expressions, and one of those
patches removed an element the script still wrote to, which blanked the whole
viewer. Now the markup lives here, the script lives in `viewer3d.js` beside it,
and `tests/test_viewer3d.py` checks the two agree and that the script's pose
maths matches `rig.model3d` exactly.

The output is plain ASCII: non-ASCII text becomes character references in the
markup and \\u escapes in the script, so the page reads correctly whatever
charset the server that hands it over claims.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from ..model3d import Assembly

JS_PATH = Path(__file__).with_name("viewer3d.js")

FIGURE = '''    <figure class="panel" style="margin:0">
      <h2>The manual's own drawing</h2>
      <div class="body">
        <img id="shot" alt="" src="steps/step01.png">
        <figcaption id="cap"></figcaption>
      </div>
    </figure>
'''

TEMPLATE = r"""<title>__TITLE__</title>
<meta name="claude:search" content="__SEARCH__">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@600;800&family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>
:root{
  --paper:#fafaf8; --card:#ffffff; --ink:#15171a; --rule:#dcdad4; --muted:#6e7075;
  --faint:#f0efea; --accent:#1f5c8b; --signal:#c6511f; --shadow:0 1px 2px rgba(18,20,24,.05);
  --floor:#f2f0ea;
}
@media (prefers-color-scheme:dark){
  :root:not([data-theme="light"]){
    --paper:#14161a; --card:#1a1d22; --ink:#eceded; --rule:#2b2f36; --muted:#9ca0a8;
    --faint:#1f232a; --accent:#6fa8d6; --signal:#e8763f; --shadow:0 1px 2px rgba(0,0,0,.5);
    --floor:#1b1e24;
  }
}
:root[data-theme="dark"]{
  --paper:#14161a; --card:#1a1d22; --ink:#eceded; --rule:#2b2f36; --muted:#9ca0a8;
  --faint:#1f232a; --accent:#6fa8d6; --signal:#e8763f; --shadow:0 1px 2px rgba(0,0,0,.5);
  --floor:#1b1e24;
}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);
  font:15px/1.55 "IBM Plex Sans",-apple-system,BlinkMacSystemFont,Helvetica,Arial,sans-serif}
.wrap{max-width:1220px;margin:0 auto;padding:26px 22px 72px}
header{display:flex;align-items:flex-end;gap:18px;flex-wrap:wrap;
  border-bottom:2px solid var(--ink);padding-bottom:14px;margin-bottom:22px}
h1{font-family:Archivo,sans-serif;font-weight:800;font-size:30px;letter-spacing:-.02em;margin:0}
.code{font-family:"IBM Plex Mono",monospace;font-size:12.5px;color:var(--muted);
  letter-spacing:.04em;margin-right:auto}
.lede{max-width:68ch;color:var(--muted);margin:0 0 24px;font-size:15.5px}
.lede b{color:var(--ink);font-weight:600}
.main{display:grid;grid-template-columns:1.4fr 1fr;gap:22px;align-items:start}
@media (max-width:900px){.main{grid-template-columns:1fr}}
.stage{border:1px solid var(--rule);border-radius:3px;background:var(--card);
  box-shadow:var(--shadow);overflow:hidden}
canvas{display:block;width:100%;height:470px;touch-action:none;cursor:grab}
canvas:active{cursor:grabbing}
.transport{display:flex;align-items:center;gap:12px;padding:10px 12px;border-top:1px solid var(--rule);flex-wrap:wrap}
.modes{display:flex}
.modes button{border-radius:0;padding:5px 11px;font-size:13px}
.modes button+button{border-left:none}
.modes button[aria-pressed="true"]{background:var(--ink);border-color:var(--ink);color:var(--paper)}
.spin[aria-pressed="true"]{border-color:var(--accent);color:var(--accent)}
.transport #play{min-width:72px;font-weight:600}
.track{position:relative;flex:1;display:flex;align-items:center;min-width:160px}
.track input{width:100%;margin:0;accent-color:var(--signal);position:relative;z-index:1;background:transparent}
.ticks{position:absolute;left:8px;right:8px;top:50%;height:0;pointer-events:none}
.ticks span{position:absolute;width:1px;height:12px;background:var(--rule);transform:translate(-50%,-50%)}
.transport .speed{width:92px;margin:0;accent-color:var(--signal)}
.speedval{font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--muted);
  min-width:44px;text-align:right;cursor:pointer;font-variant-numeric:tabular-nums}
.speedval:hover{color:var(--accent)}
.clock{font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--muted);
  min-width:92px;text-align:right;font-variant-numeric:tabular-nums}
.stagebar{display:flex;align-items:center;gap:10px;padding:9px 12px;
  border-top:1px solid var(--rule);font-size:12.5px;color:var(--muted);flex-wrap:wrap}
.stagebar .sp{margin-left:auto;display:flex;gap:6px}
button{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--rule);
  border-radius:2px;padding:5px 11px;cursor:pointer}
button:hover{border-color:var(--accent);color:var(--accent)}
button:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.rail{display:flex;gap:4px;margin:16px 0 0;flex-wrap:wrap}
.rail button{font-family:Archivo,sans-serif;font-weight:800;font-size:15px;
  width:42px;height:42px;padding:0;display:grid;place-items:center}
.rail button.done{width:auto;padding:0 14px;font-size:13px}
.rail button[aria-current="true"]{background:var(--signal);border-color:var(--signal);color:#fff}
.side{display:flex;flex-direction:column;gap:14px}
.panel{border:1px solid var(--rule);border-radius:3px;background:var(--card);box-shadow:var(--shadow)}
.panel h2{font-family:Archivo,sans-serif;font-weight:600;font-size:11px;text-transform:uppercase;
  letter-spacing:.1em;color:var(--muted);margin:0;padding:11px 14px;border-bottom:1px solid var(--rule)}
.panel .body{padding:12px 14px 14px}
.panel img{display:block;width:100%;height:auto;background:#fff;border-radius:2px}
figcaption{font-family:"IBM Plex Mono",monospace;font-size:11px;color:var(--muted);margin-top:8px}
#note{margin:0;font-size:14.5px}
.adds{padding:4px 14px 14px;margin:0;list-style:none;display:flex;flex-direction:column;gap:6px}
.adds li{display:flex;gap:10px;align-items:baseline;font-size:14px}
.adds li.none{color:var(--muted)}
.adds .sw{width:10px;height:10px;border:1px solid var(--ink);flex:0 0 auto;transform:translateY(1px)}
.adds .sw.r{border-radius:50%}
.adds .art{font-family:"IBM Plex Mono",monospace;font-size:11px;color:var(--muted);margin-left:auto}
.adds .q{font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--signal);
  font-weight:600;min-width:26px;text-align:right}
h3{font-family:Archivo,sans-serif;font-weight:600;font-size:11px;text-transform:uppercase;
  letter-spacing:.1em;color:var(--muted);margin:34px 0 12px;padding-bottom:8px;border-bottom:1px solid var(--rule)}
table{width:100%;border-collapse:collapse;font-size:13.5px}
tr.hd td{font-family:Archivo,sans-serif;font-weight:600;font-size:11px;letter-spacing:.08em;
  text-transform:uppercase;color:var(--signal);padding-top:16px;border-bottom:1px solid var(--rule)}
td{padding:6px 0;border-bottom:1px solid var(--faint);vertical-align:baseline}
td .sub{color:var(--muted);font-size:12.5px}
td.n{font-family:"IBM Plex Mono",monospace;text-align:right;white-space:nowrap;color:var(--muted)}
td.q{font-family:"IBM Plex Mono",monospace;text-align:right;width:52px;font-weight:600}
.notes{margin:30px 0 0;padding:16px 18px;border-left:3px solid var(--accent);background:var(--faint)}
.notes ul{margin:0;padding-left:17px;display:flex;flex-direction:column;gap:8px;font-size:14px;color:var(--muted)}
footer{margin-top:30px;padding-top:14px;border-top:1px solid var(--rule);
  font-size:12.5px;color:var(--muted);display:flex;gap:14px;flex-wrap:wrap}
kbd{font-family:"IBM Plex Mono",monospace;font-size:11px;border:1px solid var(--rule);
  border-bottom-width:2px;border-radius:3px;padding:0 4px}
</style>

<div class="wrap">
<header>
  <h1>__TITLE__</h1>
  <span class="code">__CODE__ &nbsp;·&nbsp; __STEPS__ steps &nbsp;·&nbsp; <span id="total"></span> components</span>
</header>

<p class="lede">__LEDE__</p>

<div class="main">
  <div>
    <div class="stage">
      <canvas id="c" aria-label="3D model of the bed at the current point in the build"></canvas>
      <div class="transport">
        <div class="modes" role="group" aria-label="Playback mode">
          <button id="modeWhole" type="button" aria-pressed="true">Whole build</button>
          <button id="modeStep" type="button" aria-pressed="false">One step</button>
        </div>
        <button id="play" type="button" aria-pressed="false">Play</button>
        <div class="track">
          <input id="scrub" type="range" aria-label="Build timeline">
          <div class="ticks" id="ticks"></div>
        </div>
        <span class="clock" id="clock"></span>
        <input id="speed" class="speed" type="range" min="0.25" max="2" step="0.05"
               aria-label="Playback speed" title="Playback speed">
        <span class="speedval" id="speedVal" title="Click to go back to 1x"></span>
      </div>
      <div class="stagebar">
        <span id="readout"></span>
        <span class="sp">
          <button id="follow" class="spin" type="button" aria-pressed="false">Follow: off</button>
          <button id="tools" class="spin" type="button" aria-pressed="true">Tools: on</button>
          <button id="spin" class="spin" type="button" aria-pressed="false">Orbit: off</button>
          <button id="reset" type="button">Reset view</button>
        </span>
      </div>
    </div>
    <div class="rail" id="rail"></div>
  </div>

  <div class="side">
    <div class="panel">
      <h2 id="head">Step 1 — what happens</h2>
      <div class="body"><p id="note"></p></div>
    </div>
    <figure class="panel" style="margin:0">
      <h2>The manual's own drawing</h2>
      <div class="body">
        <img id="shot" alt="" src="steps/step01.png">
        <figcaption id="cap"></figcaption>
      </div>
    </figure>
    <div class="panel">
      <h2>Fitted in this step</h2>
      <ul class="adds" id="adds"></ul>
    </div>
  </div>
</div>

<h3>Every component, by the step that fits it</h3>
<table id="inv"></table>

<div class="notes"><ul id="notes"></ul></div>

<footer>
  <span>Drag to orbit · <kbd>Shift</kbd>-drag to move · <kbd>⌥</kbd>-drag to look around · scroll or pinch toward the cursor · double-click to go there · <kbd>Esc</kbd> back · <kbd>space</kbd> play · <kbd>←</kbd> <kbd>→</kbd> step · <kbd>&lt;</kbd> <kbd>&gt;</kbd> speed · <kbd>f</kbd> follow</span>
  <span style="margin-left:auto">Built by Rig from the PDF · exported as glTF and OBJ</span>
</footer>
</div>
<script>
/*__DATA__*/
/*__JS__*/
document.getElementById('total').textContent = countComponents(COMPONENTS);
</script>
"""


def _round(x, nd=4):
    if isinstance(x, float):
        return round(x, nd)
    if isinstance(x, (list, tuple)):
        return [_round(v, nd) for v in x]
    if isinstance(x, dict):
        return {k: _round(v, nd) for k, v in x.items()}
    return x


def _ascii(html: str) -> str:
    """Markup gets character references, script gets \\u escapes."""
    def markup(s):
        return "".join(c if ord(c) < 128 else f"&#x{ord(c):x};" for c in s)

    def script(s):
        return "".join(c if ord(c) < 128 else f"\\u{ord(c):04x}" for c in s)

    out, pos = [], 0
    for m in re.finditer(r"(<script>)(.*?)(</script>)", html, flags=re.S):
        out.append(markup(html[pos:m.start(2)]))
        out.append(script(m.group(2)))
        pos = m.end(2)
    out.append(markup(html[pos:]))
    return "".join(out)


CONTROLS = ("<b>Drag</b> to orbit; <b>Shift-drag</b> (or Shift + swipe) moves the camera without "
            "turning it; <b>⌥-drag</b> looks around. <b>Scroll</b> (or pinch) moves you toward or away from "
            "whatever is under the cursor, along the line between it and you, and <b>double-click</b> "
            "anything to take the camera right to that spot. Reset view flies back, and <b>Follow</b> keeps "
            "the camera on whatever is being fitted at that moment.")

PAGES = {
    "malm": {
        "title": "MALM Assembly Model", "code": "AA-75286-15",
        "search": "An interactive 3D model of a flat-pack double bed frame being assembled, "
                  "step by step. Play the whole build like a video or scrub back and forth "
                  "inside one step, watching each screw turn in and out; a Follow mode takes "
                  "the camera to whatever is being fitted, one fastening at a time. Also called "
                  "an assembly viewer, build animation or exploded-view walkthrough.",
        "lede": "Every component the manual counts, and every step played out. <b>Whole build</b> "
                "plays the assembly start to finish, like one video. <b>One step</b> narrows the "
                "timeline to a single step, so you can scrub back and forth inside it — through "
                "step&nbsp;1 the hook screws turn in and back out. <b>Tools</b> shows the spanner and "
                "screwdriver doing the work, and can be switched off.",
    },
    "pax": {
        "title": "PAX Assembly Model", "code": "AA-1289393-10",
        "search": "An interactive 3D model of a flat-pack wardrobe frame being assembled, step "
                  "by step. Play the whole build like a video or scrub inside a single step, "
                  "watching cam bolts turn and nails go into the back panel; a Follow mode takes "
                  "the camera to whatever is being fitted. Also called an assembly viewer, build "
                  "animation or exploded-view walkthrough.",
        "lede": "Every component in the PAX hardware list, and every step of the manual's standing "
                "build played out. <b>Whole build</b> plays it start to finish, like one video; "
                "<b>One step</b> narrows the timeline to a single step, so you can scrub back and "
                "forth inside it. <b>Tools</b> shows the screwdriver, the hammer and the nail guide "
                "at work, and can be switched off. For the back panel the camera goes round the "
                "back, as the manual does.",
    },
}


def render(asm: Assembly, shots: list[dict], page="malm", drawings: bool = True) -> str:
    """drawings=False leaves out the panel that shows the manual's own artwork, so the
    page is entirely Rig's own output and can be shared without carrying someone
    else's drawings with it."""
    meta = PAGES[page] if isinstance(page, str) else page
    if not drawings:                 # no panel, so no filenames pointing at the crops
        shots = [{k: v for k, v in shot.items() if k != "file"} for shot in shots]
    data = ("const ASM = " + json.dumps(_round(asm.to_dict()), separators=(",", ":")) + ";\n"
            "const SHOTS = " + json.dumps(shots, separators=(",", ":")) + ";")
    data = data.replace("</", "<\\/")            # never close the script tag from inside
    js = JS_PATH.read_text(encoding="utf-8")
    assert "</script" not in js.lower()
    html = (TEMPLATE.replace("__TITLE__", meta["title"]).replace("__CODE__", meta["code"])
            .replace("__SEARCH__", meta.get("search", meta["title"]))
            .replace("__STEPS__", str(asm.steps)).replace("__LEDE__", meta["lede"] + " " + CONTROLS))
    if not drawings:
        html = html.replace(FIGURE, "")
    return _ascii(html.replace("/*__DATA__*/", data).replace("/*__JS__*/", js))


def write(asm: Assembly, out_dir: Path, shots: list[dict] | None = None, page="malm",
          drawings: bool = True, steps_from: Path | None = None) -> Path:
    out_dir = Path(out_dir)
    if shots is None:
        shots = json.loads(Path(steps_from or out_dir, "steps.json").read_text())
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "index.html"
    out.write_text(render(asm, shots, page, drawings), encoding="ascii")
    return out


if __name__ == "__main__":
    from ..model3d import malm_low_bed, pax_wardrobe
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    name = args[1] if len(args) > 1 else "malm"
    build = {"malm": malm_low_bed, "pax": pax_wardrobe}[name]
    out_dir = Path(args[0] if args else f"out/{name}3d")
    drawings = "--no-drawings" not in sys.argv          # leave the manual's artwork out
    print(write(build(), out_dir, page=name, drawings=drawings,
                steps_from=Path(f"out/{name}3d") if not out_dir.joinpath("steps.json").exists() else None))

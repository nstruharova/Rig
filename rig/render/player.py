"""A single-page player for a built manual.

The video is the thing you watch once. The player is the thing you keep open on
a phone propped against the wall while both your hands are busy, which means it
has to do what the video cannot: hold still on one step, jump back two, and show
the artwork at full size. It reads the same `Manual` the video was rendered
from, so the two can never disagree about what step four says.

Plain HTML, CSS and JS in one file, no build step and no network.
"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import os
from pathlib import Path

from ..model import Manual
from .theme import Theme


def _src(path: str | None, base: Path, embed: bool) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        return None
    if embed:
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"
    return os.path.relpath(p, base).replace(os.sep, "/")


CSS = """
:root {
  color-scheme: light dark;
  --bg:#f7f6f3; --card:#fff; --ink:#16181d; --muted:#6f7178; --rule:#e3e0da;
  --accent:#e85622; --shadow:0 1px 2px rgba(0,0,0,.05),0 8px 24px rgba(0,0,0,.06);
}
@media (prefers-color-scheme: dark) {
  :root { --bg:#121316; --card:#1b1d21; --ink:#f2f1ee; --muted:#9a9ca3;
          --rule:#2c2f35; --shadow:0 1px 2px rgba(0,0,0,.4),0 8px 24px rgba(0,0,0,.35); }
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
  font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }
.wrap { max-width:1180px; margin:0 auto; padding:28px 22px 80px; }
header { display:flex; align-items:baseline; gap:14px; flex-wrap:wrap; margin-bottom:22px; }
h1 { font-size:28px; margin:0; letter-spacing:-.01em; }
.sub { color:var(--muted); font-size:14px; }
.stage { background:var(--card); border:1px solid var(--rule); border-radius:14px;
  overflow:hidden; box-shadow:var(--shadow); }
video, .still { display:block; width:100%; background:#fff; }
.still { object-fit:contain; max-height:62vh; padding:14px; }
.bar { display:flex; gap:10px; align-items:center; padding:12px 14px;
  border-top:1px solid var(--rule); flex-wrap:wrap; }
button { font:inherit; color:var(--ink); background:var(--card); cursor:pointer;
  border:1px solid var(--rule); border-radius:9px; padding:7px 13px; }
button:hover { border-color:var(--accent); color:var(--accent); }
button[disabled] { opacity:.4; cursor:default; border-color:var(--rule); color:var(--muted); }
.now { font-weight:600; margin-right:auto; }
.now small { color:var(--muted); font-weight:400; }
.caption { padding:16px 18px 20px; border-top:1px solid var(--rule); }
.caption p { margin:6px 0 0; color:var(--muted); }
.parts { margin:26px 0 0; padding:16px 18px; background:var(--card);
  border:1px solid var(--rule); border-radius:14px; }
.parts h2, .steps h2 { font-size:13px; text-transform:uppercase; letter-spacing:.09em;
  color:var(--muted); margin:0 0 12px; }
.parts ul { margin:0; padding:0; list-style:none; display:grid; gap:6px 22px;
  grid-template-columns:repeat(auto-fill,minmax(230px,1fr)); }
.parts li { display:flex; justify-content:space-between; gap:12px; font-size:14px;
  border-bottom:1px dotted var(--rule); padding-bottom:5px; }
.parts b { font-weight:600; color:var(--accent); }
.steps { margin-top:30px; }
.grid { display:grid; gap:12px; grid-template-columns:repeat(auto-fill,minmax(215px,1fr)); }
.step { text-align:left; padding:0; overflow:hidden; display:flex; flex-direction:column; }
.step img { width:100%; height:124px; object-fit:contain; background:#fff;
  border-bottom:1px solid var(--rule); }
.step .t { padding:9px 11px 11px; font-size:13px; line-height:1.4; }
.step .n { color:var(--accent); font-weight:700; font-size:11px; letter-spacing:.06em; }
.step[aria-current="true"] { border-color:var(--accent); box-shadow:0 0 0 2px rgba(232,86,34,.2); }
.warn { margin:18px 0 0; padding:11px 14px; border-radius:10px; font-size:13.5px;
  background:rgba(232,86,34,.09); border:1px solid rgba(232,86,34,.3); }
kbd { font:12px ui-monospace,SFMono-Regular,Menlo,monospace; background:var(--bg);
  border:1px solid var(--rule); border-bottom-width:2px; border-radius:5px; padding:1px 5px; }
.hint { color:var(--muted); font-size:12.5px; margin-top:14px; }
"""

JS = """
const STEPS = __STEPS__, HAS_VIDEO = __HAS_VIDEO__;
const v = document.getElementById('v'),
      still = document.getElementById('still'),
      now = document.getElementById('now'),
      cap = document.getElementById('cap'),
      capTitle = document.getElementById('capTitle'),
      prev = document.getElementById('prev'),
      next = document.getElementById('next'),
      cards = [...document.querySelectorAll('.step')];
let i = 0;

function show(n, seek) {
  i = Math.max(0, Math.min(STEPS.length - 1, n));
  const s = STEPS[i];
  cards.forEach((c, k) => c.setAttribute('aria-current', k === i));
  now.innerHTML = `Step ${s.index} <small>of ${STEPS.length}</small>`;
  capTitle.textContent = s.title || `Step ${s.index}`;
  cap.textContent = s.body || s.narration || '';
  prev.disabled = i === 0;
  next.disabled = i === STEPS.length - 1;
  if (still && s.image) still.src = s.image;
  if (seek && HAS_VIDEO && v) { v.currentTime = s.start + 0.05; v.play().catch(() => {}); }
  cards[i].scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  history.replaceState(null, '', '#step-' + s.index);
}

cards.forEach((c, k) => c.addEventListener('click', () => show(k, true)));
prev.addEventListener('click', () => show(i - 1, true));
next.addEventListener('click', () => show(i + 1, true));

if (HAS_VIDEO && v) {
  // Follow the video rather than driving it, so scrubbing keeps the list in sync.
  v.addEventListener('timeupdate', () => {
    let k = 0;
    while (k + 1 < STEPS.length && STEPS[k + 1].start <= v.currentTime) k++;
    if (k !== i) show(k, false);
  });
}

addEventListener('keydown', e => {
  // e.target is not always an Element -- with focus on the document itself it
  // is the window, and calling .matches on that throws and kills the handler.
  const t = e.target instanceof Element ? e.target : null;
  if (t && t.closest('input,textarea,select,[contenteditable]')) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === 'ArrowRight' || e.key === 'j') { show(i + 1, true); e.preventDefault(); }
  else if (e.key === 'ArrowLeft' || e.key === 'k') { show(i - 1, true); e.preventDefault(); }
  else if (e.key === ' ' && HAS_VIDEO && v) {
    // Space is how you activate a focused button; don't also toggle playback.
    if (t && t.closest('button')) return;
    v.paused ? v.play() : v.pause();
    e.preventDefault();
  }
});

const hash = /^#step-(\\d+)$/.exec(location.hash);
show(hash ? STEPS.findIndex(s => s.index === +hash[1]) : 0, false);
"""


def write(manual: Manual, out: Path, video: str | None = None,
          poster: str | None = None, theme: Theme | None = None,
          embed: bool = False) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    base = out.parent
    e = html.escape

    steps = [{
        "index": s.index,
        "title": s.title or f"Step {s.index}",
        "body": s.body,
        "narration": s.narration,
        "start": s.start,
        "image": _src(s.image, base, embed),
    } for s in manual.steps]

    cards = "\n".join(
        f'<button class="step" type="button">'
        + (f'<img src="{e(s["image"])}" alt="Step {s["index"]}" loading="lazy">'
           if s["image"] else "")
        + f'<span class="t"><span class="n">STEP {s["index"]}</span><br>'
          f'{e(s["title"])}</span></button>'
        for s in steps)

    parts = ""
    if manual.parts:
        items = "\n".join(
            f'<li><span>{e(p.label)}</span>' +
            (f'<b>×{p.qty}</b>' if p.qty else "") + "</li>" for p in manual.parts)
        parts = f'<section class="parts"><h2>Parts</h2><ul>{items}</ul></section>'

    warn = ""
    if manual.warnings:
        warn = '<div class="warn"><b>Notes from the build:</b><br>' + "<br>".join(
            e(w) for w in manual.warnings) + "</div>"

    if video:
        stage = (f'<video id="v" controls playsinline preload="metadata"'
                 + (f' poster="{e(poster)}"' if poster else "")
                 + f'><source src="{e(video)}" type="video/mp4"></video>')
    else:
        first = steps[0]["image"] or ""
        stage = f'<img id="still" class="still" src="{e(first)}" alt="">'

    js = (JS.replace("__STEPS__", json.dumps(steps))
            .replace("__HAS_VIDEO__", "true" if video else "false"))

    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(manual.title)} — step by step</title>
<style>{CSS}</style></head><body>
<div class="wrap">
  <header>
    <h1>{e(manual.title)}</h1>
    <span class="sub">{len(manual.steps)} steps · built by Rig from {e(Path(manual.source_path).name)}</span>
  </header>
  <div class="stage">
    {stage}
    <div class="bar">
      <span class="now" id="now"></span>
      <button id="prev" type="button">← Previous</button>
      <button id="next" type="button">Next →</button>
    </div>
    <div class="caption"><strong id="capTitle"></strong><p id="cap"></p></div>
  </div>
  {warn}
  {parts}
  <section class="steps"><h2>All steps</h2><div class="grid">{cards}</div></section>
  <p class="hint"><kbd>←</kbd> <kbd>→</kbd> to move between steps{', <kbd>space</kbd> to play or pause' if video else ''}.</p>
</div>
<script>{js}</script>
</body></html>
"""
    out.write_text(doc, encoding="utf-8")
    return out

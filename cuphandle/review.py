"""F0 review page: a gallery where each detection is marked valid / invalid / unsure.

Marks are saved in the artifact database when the page is published as a
claude.ai artifact (so Claude can read them back), and in the browser's
localStorage when the file is opened locally. A live table shows the share of
valid detections above each U-shape threshold, to calibrate `u_min_frac`.
"""
from __future__ import annotations

import json
from pathlib import Path

TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cup and handle detector review</title>
<meta name="claude:search" content="A review gallery of stock chart pattern detections. Each card shows a price chart with a cup and handle pattern marked, and the reviewer marks it valid, invalid or unsure. A live table shows how the share of valid patterns changes with the U-shape threshold.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Libre+Caslon+Text&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light dark;--bg:light-dark(#fff,#0d1416);--ink:light-dark(#14161a,#e6eaeb);--mute:light-dark(#5b6168,#9aa4a8);
 --rule:light-dark(#dfe2e5,#25323a);--teal:light-dark(#0b5d63,#5cc3c9);--card:light-dark(#fff,#111b1e);
 --ok:light-dark(#1f7a3a,#5fd38a);--bad:light-dark(#b3261e,#ff8a80);--unsure:light-dark(#9a6b00,#f2c14e)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip}
header{position:sticky;top:0;z-index:3;background:var(--bg);border-bottom:1px solid var(--rule)}
.bar{max-width:1100px;margin:auto;padding:10px 16px;display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
h1{font:400 clamp(22px,3vw,32px)/1.05 "Libre Caslon Text",Georgia,serif;margin:0;flex:1 1 260px}
.prog{height:4px;background:var(--rule)}.prog i{display:block;height:100%;background:var(--teal);width:0;transition:width .2s}
.stat{font-size:14px;color:var(--mute)}.stat b{color:var(--ink);font-variant-numeric:tabular-nums}
select,button{font:inherit;font-size:16px;min-height:44px;border:1px solid var(--rule);border-radius:6px;background:var(--card);color:var(--ink);padding:0 14px;cursor:pointer}
button:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--teal);outline-offset:2px}
main{max-width:1100px;margin:auto;padding:16px}
.intro{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:24px;margin:8px 0 24px}
@media(max-width:760px){.intro{grid-template-columns:minmax(0,1fr)}}
.intro p{margin:0 0 8px;max-width:68ch}.kbd{font-size:14px;color:var(--mute)}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:4px 6px;border-bottom:1px solid var(--rule)}th:first-child,td:first-child{text-align:left}
td.cur{color:var(--teal);font-weight:600}
.card{background:var(--card);border:1px solid var(--rule);border-left:6px solid var(--rule);border-radius:6px;margin-bottom:20px;padding:12px 14px}
.card.valid{border-left-color:var(--ok)}.card.invalid{border-left-color:var(--bad)}.card.unsure{border-left-color:var(--unsure)}
.card.sel{box-shadow:0 0 0 2px var(--teal)}
.card h2{font-size:17px;margin:0;font-weight:600}
.meta{font-size:13px;color:var(--mute);margin:4px 0 8px;font-variant-numeric:tabular-nums}
.meta b{color:var(--ink)}
.card img{width:100%;height:auto;display:block;background:#fff;border-radius:4px}
.btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.btns button.on.valid{background:var(--ok);color:#fff;border-color:var(--ok)}
.btns button.on.invalid{background:var(--bad);color:#fff;border-color:var(--bad)}
.btns button.on.unsure{background:var(--unsure);color:#fff;border-color:var(--unsure)}
textarea{width:100%;margin-top:8px;font:inherit;font-size:16px;border:1px solid var(--rule);border-radius:6px;background:var(--bg);color:var(--ink);padding:6px 8px}
.save{font-size:13px;color:var(--mute)}
@media(prefers-reduced-motion:reduce){.prog i{transition:none}}
@media(max-width:600px){header{position:static}}
</style></head><body>
<header><div class="bar">
 <h1>Cup and handle: F0 detector review</h1>
 <span class="stat">reviewed <b id="n">0</b> of <b id="tot">0</b></span>
 <span class="stat">valid <b id="pv">-</b></span>
 <select id="filter" aria-label="Show">
  <option value="all">All detections</option><option value="todo">Not reviewed</option>
  <option value="valid">Valid</option><option value="invalid">Invalid</option><option value="unsure">Unsure</option>
 </select>
 <select id="sort" aria-label="Order">
  <option value="ticker">By ticker</option><option value="u">By U-shape value</option><option value="date">By date</option>
 </select>
 <button id="copy" type="button">Copy marks</button>
 <span class="save" id="save"></span>
</div><div class="prog"><i id="pg"></i></div></header>
<main>
<section class="intro">
 <div>
  <p>Each card is a historical breakout found by the detector. Judge only the <b>shape</b>: is this a real cup with a handle? Green dots are the rims, the blue dot is the cup bottom (lowest close), orange is the handle, the dashed red line is the pivot. The shaded area after the breakout is what happened next; ignore it when judging.</p>
  <p>The U-shape rule from the spec is switched off in this sample. Your marks decide where its threshold should sit (see the U threshold table).</p>
  <p class="kbd">Keys: <b>V</b> valid, <b>I</b> invalid, <b>U</b> unsure, <b>J</b>/<b>K</b> next/previous card.</p>
 </div>
 <div>
  <table><thead><tr><th>U threshold</th><th>Kept</th><th>Reviewed</th><th>Valid</th></tr></thead><tbody id="ut"></tbody></table>
  <p class="kbd">Spec value: 25%. "Kept" counts detections at or above the threshold.</p>
 </div>
</section>
<div id="list"></div>
</main>
<script id="items" type="application/json">__DATA__</script>
<script>
{
const ITEMS = JSON.parse(document.getElementById("items").textContent);
const RUN = __RUN__;
const LKEY = "cuphandle-review-" + RUN;
let marks = {};
let db = null;
let sel = 0;
const $ = id => document.getElementById(id);
const pct = (x, d = 0) => (x * 100).toFixed(d) + "%";
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

try { marks = JSON.parse(localStorage.getItem(LKEY) || "{}"); } catch (e) { marks = {}; }

function visible() {
  const f = $("filter").value, s = $("sort").value;
  let v = ITEMS.filter(it => {
    const m = (marks[it.id] || {}).mark;
    return f === "all" || (f === "todo" ? !m : m === f);
  });
  if (s === "u") v.sort((a, b) => a.signal.pattern.u_frac - b.signal.pattern.u_frac);
  else if (s === "date") v.sort((a, b) => a.signal.date.localeCompare(b.signal.date));
  else v.sort((a, b) => a.n - b.n);
  return v;
}

function card(it) {
  const p = it.signal.pattern, s = it.signal;
  const div = document.createElement("article");
  div.className = "card";
  div.id = "c-" + it.id;
  div.dataset.id = it.id;
  div.innerHTML = `<h2>${esc(it.ticker)} &middot; breakout ${esc(s.date)}</h2>
    <div class="meta">U-shape <b>${pct(p.u_frac)}</b> &middot; cup ${p.cup_bars} bars, depth ${pct(p.cup_depth, 1)}, bottom at ${pct(p.bottom_pos)} &middot;
    handle ${p.handle_bars} bars, depth ${pct(p.handle_depth, 1)}, volume ${p.handle_vol_ratio.toFixed(2)}x &middot;
    prior rise ${pct(p.prior_rise)} &middot; breakout volume ${s.volume_ratio.toFixed(2)}x</div>
    <img loading="lazy" alt="Price chart of ${esc(it.ticker)} around the ${esc(s.date)} breakout" src="${esc(it.chart)}" width="990" height="540">
    <div class="btns">
      <button type="button" class="valid" data-k="valid">Valid</button>
      <button type="button" class="invalid" data-k="invalid">Invalid</button>
      <button type="button" class="unsure" data-k="unsure">Unsure</button>
    </div>
    <textarea rows="1" id="note-${esc(it.id)}" placeholder="Note (optional)"></textarea>`;
  div.querySelectorAll(".btns button").forEach(b => b.addEventListener("click", () => setMark(it.id, b.dataset.k)));
  const ta = div.querySelector("textarea");
  ta.addEventListener("change", () => save(it.id, {note: ta.value}));
  paint(div, it.id);
  return div;
}

function paint(div, id) {
  const m = marks[id] || {};
  div.classList.remove("valid", "invalid", "unsure");
  if (m.mark) div.classList.add(m.mark);
  div.querySelectorAll(".btns button").forEach(b => b.classList.toggle("on", b.dataset.k === m.mark));
  const ta = div.querySelector("textarea");
  if (document.activeElement !== ta) ta.value = m.note || "";
}

function render() {
  const list = $("list");
  list.replaceChildren(...visible().map(card));
  sel = Math.min(sel, list.children.length - 1);
  stats();
}

function setMark(id, k) {
  save(id, {mark: (marks[id] || {}).mark === k ? null : k});
}

async function save(id, patch) {
  const m = {...(marks[id] || {}), ...patch, at: new Date().toISOString()};
  marks[id] = m;
  try { localStorage.setItem(LKEY, JSON.stringify(marks)); } catch (e) {}
  const div = $("c-" + id);
  if (div) paint(div, id);
  stats();
  if (db) {
    try {
      await db.doc("marks/" + id).set({mark: m.mark || null, note: m.note || "", at: m.at});
      $("save").textContent = "Saved";
    } catch (e) {
      $("save").textContent = "Not saved online: kept in this browser";
    }
  }
}

function stats() {
  const vals = ITEMS.map(it => (marks[it.id] || {}).mark).filter(Boolean);
  $("n").textContent = vals.length;
  $("tot").textContent = ITEMS.length;
  $("pg").style.width = pct(vals.length / ITEMS.length);
  const dec = vals.filter(v => v !== "unsure");
  $("pv").textContent = dec.length ? pct(dec.filter(v => v === "valid").length / dec.length) : "-";
  $("ut").innerHTML = [0, .05, .10, .15, .20, .25, .30].map(th => {
    const kept = ITEMS.filter(it => it.signal.pattern.u_frac >= th);
    const ms = kept.map(it => (marks[it.id] || {}).mark).filter(m => m && m !== "unsure");
    const ok = ms.filter(m => m === "valid").length;
    const cls = th === .25 ? ' class="cur"' : "";
    return `<tr><td${cls}>${pct(th)}</td><td>${kept.length}</td><td>${ms.length}</td><td>${ms.length ? pct(ok / ms.length) : "-"}</td></tr>`;
  }).join("");
}

function move(d) {
  const cards = $("list").children;
  if (!cards.length) return;
  cards[sel]?.classList.remove("sel");
  sel = Math.max(0, Math.min(cards.length - 1, sel + d));
  cards[sel].classList.add("sel");
  cards[sel].scrollIntoView({block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"});
}

document.addEventListener("keydown", e => {
  if (e.target.matches("textarea, select, input") || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key.toLowerCase();
  const cur = $("list").children[sel];
  if (k === "j") move(1);
  else if (k === "k") move(-1);
  else if (cur && "viu".includes(k) && k.length === 1) {
    setMark(cur.dataset.id, {v: "valid", i: "invalid", u: "unsure"}[k]);
    if ($("filter").value === "all") move(1);
  }
});

$("filter").addEventListener("change", () => { sel = 0; render(); });
$("sort").addEventListener("change", () => { sel = 0; render(); });
$("copy").addEventListener("click", async () => {
  const out = ITEMS.map(it => ({id: it.id, u_frac: it.signal.pattern.u_frac, ...(marks[it.id] || {})}));
  try { await navigator.clipboard.writeText(JSON.stringify(out)); $("save").textContent = "Copied"; }
  catch (e) { $("save").textContent = "Copy was blocked by the browser"; }
});

render();

if (window.claude?.use) {
  window.claude.use("db").then(d => {
    if (!d) return;
    db = d;
    $("save").textContent = "Marks save to this page";
    db.collection("marks").onSnapshot(snap => {
      snap.docs.forEach(s => {
        const v = s.data();
        const local = marks[s.id];
        if (!local || !local.at || (v.at && v.at >= local.at)) marks[s.id] = {...v};
      });
      document.querySelectorAll(".card").forEach(div => paint(div, div.dataset.id));
      stats();
    }, () => { $("save").textContent = "Online saving unavailable: marks kept in this browser"; });
  }).catch(() => {});
}
}
</script>
</body></html>
"""


def write_review(items: list[dict], out_dir: Path, run_id: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "detections.json").write_text(json.dumps(items, indent=1))
    data = json.dumps(items).replace("<", "\\u003c")
    html = TEMPLATE.replace("__DATA__", data).replace("__RUN__", json.dumps(run_id))
    path = out_dir / "index.html"
    path.write_text(html)
    return path

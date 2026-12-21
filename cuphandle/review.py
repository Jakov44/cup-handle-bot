"""F0 review page: a static HTML gallery where each detection is marked
valid / invalid / unsure. Marks are kept in the browser (localStorage) and can
be exported as JSON, so the "~90% valid" criterion of phase F0 can be measured.
"""
from __future__ import annotations

import json
from pathlib import Path

TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cup &amp; Handle - F0 detector review</title>
<style>
 body{font-family:system-ui,sans-serif;margin:0;background:#f6f6f4;color:#222}
 header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:10px 16px;
        display:flex;gap:16px;align-items:center;flex-wrap:wrap;z-index:2}
 h1{font-size:17px;margin:0}
 .stat{font-size:14px} .stat b{font-variant-numeric:tabular-nums}
 main{max-width:1100px;margin:auto;padding:16px}
 .card{background:#fff;border:1px solid #ddd;border-radius:8px;margin-bottom:18px;padding:12px}
 .card.valid{border-left:6px solid #2e7d32}.card.invalid{border-left:6px solid #c62828}
 .card.unsure{border-left:6px solid #f9a825}
 .card img{width:100%;height:auto}
 .meta{font-size:13px;color:#555;margin:6px 0;font-variant-numeric:tabular-nums}
 .btns button{margin-right:6px;padding:6px 14px;border:1px solid #bbb;border-radius:6px;background:#fafafa;cursor:pointer}
 .btns button.on{background:#222;color:#fff;border-color:#222}
 textarea{width:100%;margin-top:6px;font:inherit;font-size:13px}
 button.export{padding:6px 12px}
</style></head><body>
<header><h1>F0 detector review</h1>
<span class="stat">reviewed <b id="n">0</b>/<b id="tot"></b></span>
<span class="stat">valid <b id="pv">-</b></span>
<button class="export" onclick="exportJson()">Export marks (JSON)</button></header>
<main id="list"></main>
<script>
const ITEMS = __DATA__;
const KEY = "cuphandle-review-" + __RUN__;
let marks = JSON.parse(localStorage.getItem(KEY) || "{}");
const fmt = (x, d=1) => (x*100).toFixed(d) + "%";
function render(){
  const list = document.getElementById("list");
  list.innerHTML = "";
  ITEMS.forEach(it => {
    const m = marks[it.id] || {};
    const p = it.signal.pattern;
    const div = document.createElement("div");
    div.className = "card " + (m.mark || "");
    div.innerHTML = `<b>#${it.n} ${it.ticker}</b> - breakout ${it.signal.date}
      <div class="meta">cup ${p.cup_bars} bars, depth ${fmt(p.cup_depth)} (U ${fmt(p.u_frac,0)}, bottom at ${fmt(p.bottom_pos,0)}) |
      handle ${p.handle_bars} bars, depth ${fmt(p.handle_depth)}, vol ${p.handle_vol_ratio.toFixed(2)}x |
      prior rise ${fmt(p.prior_rise,0)} | breakout vol ${it.signal.volume_ratio.toFixed(2)}x | pivot ${p.pivot.toFixed(2)}</div>
      <img loading="lazy" src="${it.chart}">
      <div class="btns"></div>
      <textarea rows="1" placeholder="note (optional)"></textarea>`;
    const btns = div.querySelector(".btns");
    ["valid","invalid","unsure"].forEach(k => {
      const b = document.createElement("button");
      b.textContent = k; if (m.mark === k) b.className = "on";
      b.onclick = () => { marks[it.id] = {...(marks[it.id]||{}), mark:k}; save(); render(); };
      btns.appendChild(b);
    });
    const ta = div.querySelector("textarea");
    ta.value = m.note || "";
    ta.onchange = () => { marks[it.id] = {...(marks[it.id]||{}), note:ta.value}; save(); };
    list.appendChild(div);
  });
  stats();
}
function save(){ localStorage.setItem(KEY, JSON.stringify(marks)); stats(); }
function stats(){
  const vals = ITEMS.map(it => (marks[it.id]||{}).mark).filter(Boolean);
  document.getElementById("n").textContent = vals.length;
  document.getElementById("tot").textContent = ITEMS.length;
  const decided = vals.filter(v => v !== "unsure");
  document.getElementById("pv").textContent = decided.length ?
    fmt(decided.filter(v => v === "valid").length / decided.length, 0) : "-";
}
function exportJson(){
  const out = ITEMS.map(it => ({id: it.id, ticker: it.ticker, date: it.signal.date, ...(marks[it.id]||{})}));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type:"application/json"}));
  a.download = "review_marks.json"; a.click();
}
render();
</script></body></html>
"""


def write_review(items: list[dict], out_dir: Path, run_id: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "detections.json").write_text(json.dumps(items, indent=1))
    html = TEMPLATE.replace("__DATA__", json.dumps(items)).replace("__RUN__", json.dumps(run_id))
    path = out_dir / "index.html"
    path.write_text(html)
    return path

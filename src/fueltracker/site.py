"""Builds the dashboard in docs/ from data/: one HTML page, the data files to download, and nothing else."""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from html import escape
from pathlib import Path

from . import analysis as A
from . import store
from .charts import fmt, line_chart

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def d(day: date, year: bool = True) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}" + (f" {day.year}" if year else "")


def month_name(ym: str) -> str:
    y, m = ym.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def money(v: float | None) -> str:
    return "–" if v is None else f"{v:,.2f}"


def delta(v: float | None, pct: float | None = None) -> str:
    """A change with an arrow and words, so its meaning never rests on colour alone."""
    if v is None:
        return '<span class="chg">no earlier price</span>'
    if v == 0:
        return '<span class="chg same">no change</span>'
    cls, arrow, word = ("up", "▲", "up") if v > 0 else ("down", "▼", "down")
    p = f", {abs(pct):.1f}%" if pct is not None else ""
    return f'<span class="chg {cls}"><span aria-hidden="true">{arrow}</span> {word} {abs(v):,.2f}{p}</span>'


def build(root: Path) -> Path:
    data, out = root / "data", root / "docs"
    prices = store.read_prices(data / "pump_prices.csv")
    cpi = store.read_cpi(data / "cpi.csv")
    meta = json.loads((data / "sources.json").read_text()) if (data / "sources.json").exists() else {}
    out.mkdir(exist_ok=True)
    (out / "data").mkdir(exist_ok=True)
    for f in ("pump_prices.csv", "cpi.csv", "updates.md"):
        if (data / f).exists():
            shutil.copyfile(data / f, out / "data" / f)
    (out / "data" / "latest.json").write_text(json.dumps(latest(prices), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / ".nojekyll").write_text("")
    (out / "index.html").write_text(render(prices, cpi, meta), encoding="utf-8")
    return out / "index.html"


def latest(prices) -> dict:
    """The newest price list as plain data, for other people's apps: every town, with the change on the list before."""
    ps = A.periods(prices)
    if not ps:
        return {"period": None, "towns": {}}
    now, before = ps[-1], ps[-2] if len(ps) > 1 else None
    out = {}
    for town, t in sorted(now.prices.items()):
        old = before.prices.get(town) if before else None
        out[town] = {f: {"price": getattr(t, f), "change": A.change(getattr(old, f) if old else None, getattr(t, f))}
                     for f in A.FUELS}
    return {"currency": "KES", "unit": "litre", "source": "EPRA maximum pump prices",
            "period": {"start": now.start.isoformat(), "end": now.end.isoformat()},
            "previous_period": {"start": before.start.isoformat(), "end": before.end.isoformat()} if before else None,
            "towns": out}


def render(prices, cpi, meta) -> str:
    ps = A.periods(prices)
    if not ps:
        return "<!DOCTYPE html><title>No data yet</title><p>No data yet.</p>"
    now, prev = ps[-1], (ps[-2] if len(ps) > 1 else None)
    year_ago = A.in_force(ps, date(now.start.year - 1, now.start.month, min(now.start.day + 5, 28)))
    nb = now.prices["Nairobi"]

    # ---- the price board ----
    board = []
    for f in A.FUELS:
        v = getattr(nb, f)
        before = getattr(prev.prices.get("Nairobi"), f, None) if prev else None
        yago = getattr(year_ago.prices.get("Nairobi"), f, None) if year_ago else None
        yc = A.change(yago, v)
        board.append(f'''<div class="fuel fuel-{f}">
      <h3><i class="key k-{f}" aria-hidden="true"></i>{A.LABEL[f]}</h3>
      <p class="price">{money(v)}</p>
      <p class="per">KES a litre</p>
      <p>{delta(A.change(before, v))} <span class="since">on last month</span></p>
      <p>{delta(yc, yc / yago * 100 if yc is not None and yago else None)} <span class="since">on a year ago</span></p>
    </div>''')

    # ---- Nairobi over time: one point per day in force, drawn as steps ----
    days, vals = [], {f: [] for f in A.FUELS}
    labels = {}
    day = ps[0].start
    i = 0
    while day <= now.last:
        p = A.in_force(ps, day)
        t = p.prices.get("Nairobi") if p else None
        days.append(d(day))
        for f in A.FUELS:
            vals[f].append(getattr(t, f) if t else None)
        if day.day == 1 and day.month in (1, 4, 7, 10):
            labels[i] = f"{MONTHS[day.month - 1]} {day.year}" if day.month == 1 else MONTHS[day.month - 1]
        day = date.fromordinal(day.toordinal() + 1)
        i += 1
    nairobi_chart = line_chart(days, [{"name": A.LABEL[f], "cls": f"s-{f}", "values": vals[f]} for f in A.FUELS],
                               step=True, decimals=2, x_labels=labels, label="Nairobi pump prices each day")

    # ---- fuel against the consumer price index ----
    base, idx = A.indexed(ps, cpi)
    months = sorted({m for s in idx.values() for m, _ in s})
    lookup = {k: dict(v) for k, v in idx.items()}
    idx_labels = {i: month_name(m) if m.endswith("-01") else MONTHS[int(m[5:]) - 1]
                  for i, m in enumerate(months) if m.endswith(("-01", "-07"))}
    index_chart = line_chart([month_name(m) for m in months],
                             [{"name": A.LABEL[f], "cls": f"s-{f}", "values": [lookup[f].get(m) for m in months]} for f in A.FUELS]
                             + [{"name": "Consumer prices", "cls": "s-cpi", "values": [lookup["cpi"].get(m) for m in months]}],
                             decimals=1, x_labels=idx_labels, ref=100, ref_label=f"{month_name(base)} = 100",
                             label="Fuel prices and consumer prices, indexed") if base else ""
    cpi_last = max((m for m in cpi if "cpi_index" in cpi[m]), default=None)
    fuel_last = months[-1] if months else None
    idx_rows = []
    for m in months:
        idx_rows.append(f"<tr><td>{month_name(m)}</td>" + "".join(
            f'<td class="num">{fmt(lookup[k][m], 1) if m in lookup[k] else "–"}</td>' for k in (*A.FUELS, "cpi")) + "</tr>")
    p_up = lookup["petrol"].get(cpi_last) if cpi_last else None
    c_up = lookup["cpi"].get(cpi_last) if cpi_last else None

    # ---- inflation since 2014 ----
    cm = sorted(cpi)
    infl_labels = {i: m[:4] for i, m in enumerate(cm) if m.endswith("-01") and int(m[:4]) % 2 == 0}
    infl_series = [("Headline", "s-cpi", "inflation"), ("Transport", "s-petrol", "transport_inflation"),
                   ("Food", "s-diesel", "food_inflation")]
    inflation_chart = line_chart([month_name(m) for m in cm],
                                 [{"name": n, "cls": c, "values": [cpi[m].get(k) for m in cm]} for n, c, k in infl_series],
                                 unit="%", decimals=1, x_labels=infl_labels, ref=0, ref_label="",
                                 label="Inflation since 2014")
    latest_infl = cm[-1]
    comp_last = max((m for m in cm if "transport_inflation" in cpi[m]), default=None)
    infl_rows = "".join(
        f"<tr><td>{month_name(m)}</td><td class='num'>{cpi[m].get('inflation', '–')}</td>"
        f"<td class='num'>{cpi[m].get('transport_inflation', '–')}</td><td class='num'>{cpi[m].get('food_inflation', '–')}</td>"
        f"<td class='num'>{cpi[m].get('housing_inflation', '–')}</td></tr>"
        for m in reversed(cm[-36:]))

    # ---- towns ----
    towns = A.towns_now(now)
    cheapest = min((t for t in towns if t["petrol"]), key=lambda t: t["petrol"])
    dearest = max((t for t in towns if t["petrol"]), key=lambda t: t["petrol"])
    town_json = json.dumps({
        "towns": towns,
        "previous": {t: {f: getattr(p, f) for f in A.FUELS} for t, p in (prev.prices.items() if prev else [])},
    }, separators=(",", ":")).replace("</", "<\\/")

    # ---- biggest moves in Nairobi ----
    def lasted(p):
        n = (p.last - p.start).days + 1
        return "replaced the next day" if n == 1 else f"replaced after {n} days"
    revised_starts = {p.start: lasted(p) for p in ps if p.revised}
    moves = "".join(
        f"<tr><td>{d(start)}{f' <span class=sub>({revised_starts[start]})</span>' if start in revised_starts else ''}</td><td><i class='key k-{f}' aria-hidden='true'></i>{A.LABEL[f]}</td>"
        f"<td class='num'>{money(a)}</td><td class='num'>{money(b)}</td><td class='num'>{delta(ch)}</td></tr>"
        for _, start, f, a, b, ch in A.biggest_moves(ps))

    # ---- Nairobi period table ----
    period_rows = "".join(
        f"<tr><td>{d(p.start)}</td><td>{d(p.last)}{' <span class=sub>(revised)</span>' if p.revised else ''}"
        f"{' <span class=sub>(late review)</span>' if (p.last - p.end).days > 2 else ''}</td>"
        + "".join(f"<td class='num'>{money(getattr(p.prices.get('Nairobi'), f, None))}</td>" for f in A.FUELS) + "</tr>"
        for p in reversed(ps) if "Nairobi" in p.prices)

    revised = [p for p in ps if p.revised]
    fetched = meta.get("epra", {}).get("updated") or meta.get("epra", {}).get("fetched", "")
    fetched_txt = d(datetime.fromisoformat(fetched).date()) if fetched else "–"
    n_rows = len(prices)

    return PAGE.format(
        css=CSS, js=JS,
        period=f"{d(now.start)} to {d(now.end)}",
        board="".join(board),
        nairobi_chart=nairobi_chart, period_rows=period_rows,
        first_period=d(ps[0].start), n_periods=len(ps),
        revised_note=(f" EPRA reissued prices partway through {len(revised)} period"
                      f"{'s' if len(revised) != 1 else ''} ({', '.join(d(p.start) for p in revised)}); "
                      "each price is shown for the days it was actually in force.") if revised else "",
        index_chart=index_chart, idx_rows="".join(idx_rows),
        idx_base=month_name(base) if base else "", idx_last=month_name(cpi_last) if cpi_last else "",
        idx_sentence=(f"Between {month_name(base)} and {month_name(cpi_last)}, the price of super petrol in Nairobi rose "
                      f"{p_up - 100:.0f}%, while consumer prices as a whole rose {c_up - 100:.0f}%."
                      if p_up and c_up else ""),
        fuel_last=month_name(fuel_last) if fuel_last else "",
        inflation_chart=inflation_chart, infl_rows=infl_rows, latest_infl=month_name(latest_infl),
        latest_infl_value=f"{cpi[latest_infl]['inflation']:.1f}",
        comp_last=month_name(comp_last) if comp_last else "",
        town_json=town_json, n_towns=len(towns),
        cheapest=f"{escape(cheapest['town'])} (KES {money(cheapest['petrol'])})",
        dearest=f"{escape(dearest['town'])} (KES {money(dearest['petrol'])})",
        moves=moves, fetched=fetched_txt, n_rows=f"{n_rows:,}",
        cpi_first=month_name(cm[0]),
    )


CSS = """
:root { color-scheme: light; --plane: #f3f4f6; --surface: #fff; --ink: #14181f; --ink-2: #5b616b; --line: #e5e7eb;
  --axis: #c4c8ce; --petrol: #257de0; --diesel: #f47230; --kerosene: #00b894; --cpi: #14181f; --up: #b3261e;
  --down: #116b2f; --ring: rgba(20,24,31,.09); }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --plane: #0f1115; --surface: #191b20; --ink: #eceef1;
  --ink-2: #a1a6ae; --line: #2b2e35; --axis: #464a52; --petrol: #338ced; --diesel: #e76624; --kerosene: #00a888;
  --cpi: #eceef1; --up: #ff8a80; --down: #5fd38d; --ring: rgba(255,255,255,.08); } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--plane); color: var(--ink); font: 16px/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 1040px; margin: 0 auto; padding: 36px 20px 72px; }
header h1 { font-size: clamp(1.9rem, 4vw, 2.7rem); line-height: 1.1; letter-spacing: -.02em; margin: 0 0 10px; }
header p { color: var(--ink-2); max-width: 64ch; margin: 0 0 6px; }
h2 { font-size: 1.3rem; margin: 0 0 4px; letter-spacing: -.01em; }
.lede { color: var(--ink-2); max-width: 70ch; margin: 0 0 14px; }
section { background: var(--surface); border-radius: 12px; box-shadow: 0 0 0 1px var(--ring); padding: 24px 26px; margin-top: 18px; }
.board { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0; margin-top: 6px; }
.fuel { padding: 6px 22px 4px; border-left: 1px solid var(--line); }
.fuel:first-child { border-left: 0; padding-left: 0; }
.fuel h3 { font-size: .95rem; margin: 0; font-weight: 600; display: flex; align-items: center; gap: 8px; }
.fuel p { margin: 0; }
.price { font-size: clamp(2.4rem, 5vw, 3.4rem); font-weight: 700; letter-spacing: -.02em; line-height: 1.05; margin-top: 6px !important; }
.per { color: var(--ink-2); font-size: .85rem; margin-bottom: 10px !important; }
.chg { font-weight: 600; font-size: .9rem; white-space: nowrap; }
.chg.up { color: var(--up); } .chg.down { color: var(--down); } .chg.same { color: var(--ink-2); }
.since { color: var(--ink-2); font-size: .85rem; }
.key { display: inline-block; width: 14px; height: 4px; border-radius: 2px; vertical-align: middle; margin-right: 6px; }
.k-petrol { background: var(--petrol); } .k-diesel { background: var(--diesel); } .k-kerosene { background: var(--kerosene); }
.k-cpi { background: var(--cpi); }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; list-style: none; padding: 0; margin: 4px 0 0; color: var(--ink-2); font-size: .88rem; }
.legend li { display: flex; align-items: center; }
.chart { width: 100%; height: auto; display: block; margin-top: 8px; overflow: visible; }
.chart text { font: 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
.chart .tick { fill: var(--ink-2); font-variant-numeric: tabular-nums; }
.chart .grid { stroke: var(--line); stroke-width: 1; }
.chart .ref { stroke: var(--ink-2); stroke-width: 1.5; stroke-dasharray: 6 4; }
.chart .line { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.chart .s-petrol { stroke: var(--petrol); } .chart .s-diesel { stroke: var(--diesel); }
.chart .s-kerosene { stroke: var(--kerosene); } .chart .s-cpi { stroke: var(--cpi); }
.chart .hit { fill: transparent; } .chart .cross { stroke: var(--axis); stroke-width: 1; }
.scroll { overflow-x: auto; }
details { margin-top: 12px; } summary { cursor: pointer; color: var(--ink-2); font-size: .92rem; }
table { width: 100%; border-collapse: collapse; font-size: .93rem; margin-top: 10px; }
th { text-align: left; font-size: .8rem; color: var(--ink-2); font-weight: 600; padding: 7px 8px; border-bottom: 1px solid var(--line); }
td { padding: 7px 8px; border-bottom: 1px solid var(--line); }
th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
th button { all: unset; cursor: pointer; } th button:focus-visible { outline: 2px solid var(--petrol); border-radius: 3px; }
.sub { color: var(--ink-2); font-size: .85rem; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 0 28px; }
.finder { display: flex; flex-wrap: wrap; gap: 10px; align-items: end; margin: 8px 0 4px; }
.finder label { display: flex; flex-direction: column; gap: 4px; font-size: .85rem; color: var(--ink-2); }
select, input { font: inherit; color: var(--ink); background: var(--surface); border: 1px solid var(--axis); border-radius: 8px; padding: 8px 10px; min-width: 220px; }
.town-card { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin: 14px 0 4px; }
.town-card div b { display: block; font-size: 1.6rem; letter-spacing: -.01em; }
.town-card div span { color: var(--ink-2); font-size: .86rem; }
.town-card div .fill { display: block; margin-top: 4px; color: var(--ink); font-weight: 600; }
#litres { width: 8rem; }
.tablewrap { max-height: 420px; overflow: auto; border-top: 1px solid var(--line); margin-top: 10px; }
.tablewrap table { margin-top: 0; } .tablewrap th { position: sticky; top: 0; background: var(--surface); }
footer { color: var(--ink-2); font-size: .88rem; margin-top: 26px; }
a { color: var(--petrol); }
#tip { position: fixed; pointer-events: none; background: var(--ink); color: var(--surface); padding: 6px 9px; border-radius: 6px;
  font-size: .82rem; max-width: 300px; display: none; z-index: 5; }
@media (max-width: 720px) {
  .board, .town-card { grid-template-columns: 1fr; }
  .fuel { border-left: 0; border-top: 1px solid var(--line); padding: 14px 0 10px; }
  .fuel:first-child { border-top: 0; }
  .two { grid-template-columns: 1fr; }
  section { padding: 18px; }
  .scroll .chart { min-width: 600px; }
}
"""

JS = r"""
(function () {
  // Hover: one crosshair per chart showing every line's value on that day or month.
  var tip = document.getElementById("tip");
  document.querySelectorAll(".chart .hit").forEach(function (rect) {
    var svg = rect.ownerSVGElement, line = svg.querySelector(".cross");
    var pts = rect.getAttribute("data-points").split(";;").map(function (p) { var a = p.split("|"); return [+a[0], a[2]]; });
    rect.addEventListener("mousemove", function (e) {
      var pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
      var x = pt.matrixTransform(svg.getScreenCTM().inverse()).x, best = pts[0];
      for (var i = 0; i < pts.length; i++) if (Math.abs(pts[i][0] - x) < Math.abs(best[0] - x)) best = pts[i];
      line.setAttribute("x1", best[0]); line.setAttribute("x2", best[0]); line.setAttribute("visibility", "visible");
      tip.textContent = best[1]; tip.style.display = "block";
      tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (e.clientY + 14) + "px";
    });
    rect.addEventListener("mouseleave", function () { tip.style.display = "none"; line.setAttribute("visibility", "hidden"); });
  });

  // The town finder and the sortable table of every town.
  var data = JSON.parse(document.getElementById("towns").textContent);
  var towns = data.towns, select = document.getElementById("town"), card = document.getElementById("town-card"), litres = document.getElementById("litres");
  var nairobi = towns.filter(function (t) { return t.town === "Nairobi"; })[0];
  function money(v) { return v == null ? "–" : v.toLocaleString("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function diff(v, ref, label) {
    if (v == null || ref == null) return "";
    var d = Math.round((v - ref) * 100) / 100;
    if (d === 0) return "same as " + label;
    return money(Math.abs(d)) + (d > 0 ? " more than " : " less than ") + label;
  }
  towns.forEach(function (t) { var o = document.createElement("option"); o.value = t.town; o.textContent = t.town; select.appendChild(o); });
  function show(name) {
    var t = towns.filter(function (x) { return x.town === name; })[0], prev = data.previous[name] || {};
    card.innerHTML = "";
    [["petrol", "Super petrol"], ["diesel", "Diesel"], ["kerosene", "Kerosene"]].forEach(function (f) {
      var div = document.createElement("div"), b = document.createElement("b"), s = document.createElement("span");
      b.textContent = "KES " + money(t[f[0]]);
      var parts = [f[1]];
      if (name !== "Nairobi") parts.push(diff(t[f[0]], nairobi[f[0]], "Nairobi"));
      if (prev[f[0]] != null) parts.push(diff(t[f[0]], prev[f[0]], "last month"));
      s.textContent = parts.filter(Boolean).join(", ");
      div.appendChild(b); div.appendChild(s);
      var tank = parseFloat(litres.value);
      if (tank > 0 && t[f[0]] != null) {
        var fill = document.createElement("span");
        fill.className = "fill";
        fill.textContent = "KES " + money(tank * t[f[0]]) + " for " + tank.toLocaleString("en-KE") + (tank === 1 ? " litre" : " litres");
        div.appendChild(fill);
      }
      card.appendChild(div);
    });
  }
  select.value = "Nairobi"; show("Nairobi");
  select.addEventListener("change", function () { show(select.value); });
  litres.addEventListener("input", function () { show(select.value); });

  var body = document.getElementById("town-rows"), filter = document.getElementById("filter"), sortKey = "town", asc = true;
  function draw() {
    var q = filter.value.trim().toLowerCase();
    var rows = towns.filter(function (t) { return t.town.toLowerCase().indexOf(q) !== -1; });
    rows.sort(function (a, b) { var x = a[sortKey], y = b[sortKey]; if (x == null) return 1; if (y == null) return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1); });
    body.innerHTML = "";
    rows.forEach(function (t) {
      var tr = document.createElement("tr");
      [["town", false], ["petrol", true], ["diesel", true], ["kerosene", true], ["vs_ref", true]].forEach(function (c) {
        var td = document.createElement("td"); if (c[1]) td.className = "num";
        var v = t[c[0]];
        td.textContent = c[0] === "town" ? v : c[0] === "vs_ref" ? (v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + money(Math.abs(v))) : money(v);
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    document.getElementById("count").textContent = rows.length + " of " + towns.length + " towns";
  }
  document.querySelectorAll("th button[data-key]").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.getAttribute("data-key"); asc = sortKey === k ? !asc : true; sortKey = k;
      document.querySelectorAll("th[aria-sort]").forEach(function (th) { th.removeAttribute("aria-sort"); });
      b.parentNode.setAttribute("aria-sort", asc ? "ascending" : "descending"); draw();
    });
  });
  filter.addEventListener("input", draw); draw();
})();
"""

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>What fuel costs in Kenya: pump prices and inflation</title>
<meta name="description" content="Kenya's maximum pump prices for every town, set monthly by EPRA, alongside consumer price inflation. Updated automatically.">
<style>{css}</style>
</head>
<body>
<main>
<header>
  <h1>What fuel costs in Kenya</h1>
  <p>The maximum pump prices EPRA sets for every town each month, alongside the consumer price index. Collected automatically from the sources and checked before anything is published.</p>
  <p class="sub">Prices last updated {fetched}.</p>
</header>

<section aria-labelledby="now">
  <h2 id="now">Nairobi, {period}</h2>
  <div class="board">{board}</div>
</section>

<section aria-labelledby="history">
  <h2 id="history">Nairobi pump prices since {first_period}</h2>
  <p class="lede">The price in force each day, across {n_periods} pricing periods.{revised_note}</p>
  <ul class="legend"><li><i class="key k-petrol"></i>Super petrol</li><li><i class="key k-diesel"></i>Diesel</li><li><i class="key k-kerosene"></i>Kerosene</li></ul>
  <div class="scroll">{nairobi_chart}</div>
  <details><summary>Show every period as a table</summary>
  <div class="tablewrap"><table><thead><tr><th>From</th><th>Until</th><th class="num">Super petrol</th><th class="num">Diesel</th><th class="num">Kerosene</th></tr></thead>
  <tbody>{period_rows}</tbody></table></div></details>
</section>

<section aria-labelledby="index">
  <h2 id="index">Fuel against everything else</h2>
  <p class="lede">Nairobi pump prices and the consumer price index, each set to 100 in {idx_base}. {idx_sentence} Consumer price figures run to {idx_last}; they're published a few months after the month they cover.</p>
  <ul class="legend"><li><i class="key k-petrol"></i>Super petrol</li><li><i class="key k-diesel"></i>Diesel</li><li><i class="key k-kerosene"></i>Kerosene</li><li><i class="key k-cpi"></i>Consumer prices, all items</li></ul>
  <div class="scroll">{index_chart}</div>
  <details><summary>Show as a table</summary>
  <div class="tablewrap"><table><thead><tr><th>Month</th><th class="num">Super petrol</th><th class="num">Diesel</th><th class="num">Kerosene</th><th class="num">Consumer prices</th></tr></thead>
  <tbody>{idx_rows}</tbody></table></div></details>
</section>

<section aria-labelledby="towns-h">
  <h2 id="towns-h">Every town, {period}</h2>
  <p class="lede">Super petrol is cheapest in {cheapest} and dearest in {dearest}. EPRA's prices include the cost of moving fuel inland from Mombasa, where it lands, so towns far from the coast pay more.</p>
  <div class="finder"><label for="town">Your town<select id="town"></select></label><label for="litres">Litres to fill<input id="litres" type="number" inputmode="decimal" min="1" max="1000" step="any" placeholder="40"></label></div>
  <div class="town-card" id="town-card" aria-live="polite"></div>
  <div class="finder"><label for="filter">Search the table<input id="filter" type="search" placeholder="Town name"></label><span class="sub" id="count"></span></div>
  <div class="tablewrap"><table><thead><tr>
    <th aria-sort="ascending"><button data-key="town">Town</button></th>
    <th class="num"><button data-key="petrol">Super petrol</button></th>
    <th class="num"><button data-key="diesel">Diesel</button></th>
    <th class="num"><button data-key="kerosene">Kerosene</button></th>
    <th class="num"><button data-key="vs_ref">Petrol vs Nairobi</button></th>
  </tr></thead><tbody id="town-rows"></tbody></table></div>
  <script type="application/json" id="towns">{town_json}</script>
</section>

<section aria-labelledby="infl">
  <h2 id="infl">Inflation since {cpi_first}</h2>
  <p class="lede">How much prices rose on the same month a year before. Overall inflation was {latest_infl_value}% in {latest_infl}. The transport and food figures run to {comp_last}.</p>
  <ul class="legend"><li><i class="key k-cpi"></i>All items</li><li><i class="key k-petrol"></i>Transport</li><li><i class="key k-diesel"></i>Food</li></ul>
  <div class="scroll">{inflation_chart}</div>
  <details><summary>Show the last three years as a table</summary>
  <div class="tablewrap"><table><thead><tr><th>Month</th><th class="num">All items</th><th class="num">Transport</th><th class="num">Food</th><th class="num">Housing and fuel</th></tr></thead>
  <tbody>{infl_rows}</tbody></table></div></details>
</section>

<section aria-labelledby="moves">
  <h2 id="moves">The biggest monthly moves in Nairobi</h2>
  <table><thead><tr><th>From</th><th>Fuel</th><th class="num">Before</th><th class="num">After</th><th class="num">Change</th></tr></thead>
  <tbody>{moves}</tbody></table>
</section>

<section aria-labelledby="about">
  <h2 id="about">About the data</h2>
  <div class="two">
    <div>
      <p><b>Pump prices</b> come from <a href="https://www.epra.go.ke/pump-prices">EPRA's pump-price page</a>, the Energy and Petroleum Regulatory Authority's table of maximum prices for every town. They're the most a station may charge, including VAT. EPRA's page only keeps about two years, so this project keeps every price it has seen: {n_rows} so far.</p>
      <p><b>Consumer prices</b> are the Kenya National Bureau of Statistics' monthly index, read from the <a href="https://data.imf.org/">IMF's data service</a>, which republishes it.</p>
    </div>
    <div>
      <p>An update runs on the 15th and 16th of every month, after EPRA's announcement, and on the 1st. Before anything is saved it checks that prices are in a sensible range, that every period has Nairobi and enough towns, and that no month of consumer prices is missing. What each update changed is in the <a href="data/updates.md">update log</a>.</p>
      <p>Download: <a href="data/pump_prices.csv">pump_prices.csv</a> (every town and period), <a href="data/cpi.csv">cpi.csv</a> (the index and inflation by month), <a href="data/latest.json">latest.json</a> (the current list with the change on the last one, for use in other apps).</p>
    </div>
  </div>
</section>

<footer>Made by Leonard Kiprotich. Code and data on <a href="https://github.com/LEONARD-CCNA/kenya-fuel-tracker">GitHub</a>. Not affiliated with EPRA, KNBS or the IMF.</footer>
</main>
<div id="tip" role="tooltip"></div>
<script>{js}</script>
</body>
</html>
"""

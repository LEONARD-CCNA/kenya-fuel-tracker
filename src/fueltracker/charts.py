"""SVG line charts drawn in Python, so the dashboard is a static page that loads fast and works without a library.

Marks follow one spec: 2px lines, hairline grid, labels in text colours. Each chart carries its points for the hover
crosshair, and the page shows the same numbers in tables.
"""

from __future__ import annotations

import math
from html import escape


def nice(lo: float, hi: float, count: int = 5) -> list[float]:
    span = hi - lo or 1
    raw = span / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw)
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v < hi + step * 0.999:
        ticks.append(round(v, 6))
        v += step
    return ticks


def fmt(v: float, decimals: int = 0) -> str:
    return f"{v:,.{decimals}f}"


def line_chart(xs: list[str], series: list[dict], *, height=300, width=760, step=False, unit="", decimals=0,
               x_labels: dict[int, str] | None = None, zero=False, label="", ref: float | None = None,
               ref_label: str = "") -> str:
    """series: [{"name", "cls", "values": [float|None per x]}]. xs: one label per point, used in the tooltip."""
    left, right, top, bottom = 56, 16, 16, 30
    pw, ph = width - left - right, height - top - bottom
    vals = [v for s in series for v in s["values"] if v is not None] + ([ref] if ref is not None else [])
    lo, hi = (0 if zero else min(vals)), max(vals)
    pad = (hi - lo) * 0.06 or 1
    ticks = nice(lo - (0 if zero else pad), hi + pad)
    y0, y1 = ticks[0], ticks[-1]
    n = len(xs)

    def X(i):
        return left + (i / max(n - 1, 1)) * pw

    def Y(v):
        return top + ph - (v - y0) / (y1 - y0) * ph

    out = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)}">']
    for t in ticks:
        out.append(f'<line class="grid" x1="{left}" x2="{width - right}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>')
        out.append(f'<text class="tick" x="{left - 8}" y="{Y(t) + 4:.1f}" text-anchor="end">{fmt(t, 0 if t == int(t) else 1)}{unit}</text>')
    for i, text in (x_labels or {}).items():
        out.append(f'<text class="tick" x="{X(i):.1f}" y="{height - 8}" text-anchor="middle">{escape(text)}</text>')
    if ref is not None:
        out.append(f'<line class="ref" x1="{left}" x2="{width - right}" y1="{Y(ref):.1f}" y2="{Y(ref):.1f}"/>')
        out.append(f'<text class="tick" x="{width - right}" y="{Y(ref) - 6:.1f}" text-anchor="end">{escape(ref_label)}</text>')
    for s in series:
        parts, d = [], ""
        prev = None
        for i, v in enumerate(s["values"]):
            if v is None:
                prev = None
                continue
            x, y = X(i), Y(v)
            if prev is None:
                d += f"M{x:.1f},{y:.1f}"
            elif step:
                d += f"H{x:.1f}V{y:.1f}"
            else:
                d += f"L{x:.1f},{y:.1f}"
            prev = v
        parts.append(f'<path class="line {s["cls"]}" d="{d}"/>')
        out.extend(parts)
    # one hover layer for the whole chart: at each x, every series' value
    points = []
    for i, x in enumerate(xs):
        vals_here = [f'{s["name"]} {fmt(s["values"][i], decimals)}{unit}' for s in series if s["values"][i] is not None]
        ys = [f'{Y(s["values"][i]):.1f}' for s in series if s["values"][i] is not None]
        if vals_here:
            points.append(f'{X(i):.1f}|{",".join(ys)}|{x}: ' + "; ".join(vals_here))
    out.append(f'<rect class="hit" x="{left}" y="{top}" width="{pw}" height="{ph}" data-points="{escape(";;".join(points))}"/>')
    out.append(f'<line class="cross" x1="0" x2="0" y1="{top}" y2="{top + ph}" visibility="hidden"/>')
    out.append("</svg>")
    return "".join(out)

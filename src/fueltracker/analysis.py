"""The figures the dashboard shows, worked out from data/ with nothing but the standard library."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .sources import PumpPrice
from .store import effective_periods

FUELS = ("petrol", "diesel", "kerosene")
LABEL = {"petrol": "Super petrol", "diesel": "Diesel", "kerosene": "Kerosene"}


@dataclass
class Period:
    start: date
    end: date          # as announced
    last: date         # last day in force (cut short by a revision, or stretched by a late review)
    prices: dict[str, PumpPrice]  # by town

    @property
    def revised(self) -> bool:
        return self.last < self.end - timedelta(days=3)


def periods(prices: dict[tuple[date, str], PumpPrice]) -> list[Period]:
    by_start: dict[date, dict[str, PumpPrice]] = {}
    for p in prices.values():
        by_start.setdefault(p.start, {})[p.town] = p
    return [Period(s, e, last, by_start[s]) for s, e, last in effective_periods(prices)]


def in_force(ps: list[Period], day: date) -> Period | None:
    for p in reversed(ps):
        if p.start <= day:
            return p if day <= p.last else None
    return None


def change(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round(b - a, 2)


def monthly_in_force(ps: list[Period], town: str = "Nairobi") -> list[tuple[str, dict[str, float]]]:
    """The price in force on the 20th of each month, so revisions and late reviews are handled the same way."""
    if not ps:
        return []
    out = []
    y, m = ps[0].start.year, ps[0].start.month
    last = ps[-1].last
    while date(y, m, 20) <= last:
        p = in_force(ps, date(y, m, 20))
        if p and town in p.prices:
            t = p.prices[town]
            out.append((f"{y}-{m:02d}", {f: getattr(t, f) for f in FUELS}))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def indexed(ps: list[Period], cpi: dict[str, dict[str, float]], town: str = "Nairobi"):
    """Fuel prices and the consumer price index, each set to 100 in the first month they both cover."""
    fuel = dict(monthly_in_force(ps, town))
    months = [m for m in sorted(fuel) if "cpi_index" in cpi.get(m, {})]
    if not months:
        return None, {}
    base = months[0]
    series = {f: [(m, fuel[m][f] / fuel[base][f] * 100) for m in sorted(fuel) if fuel[m].get(f) and fuel[base].get(f)]
              for f in FUELS}
    series["cpi"] = [(m, cpi[m]["cpi_index"] / cpi[base]["cpi_index"] * 100)
                     for m in sorted(cpi) if m >= base and "cpi_index" in cpi[m]]
    return base, series


def biggest_moves(ps: list[Period], town: str = "Nairobi", n: int = 8):
    moves = []
    for a, b in zip(ps, ps[1:]):
        if town not in a.prices or town not in b.prices:
            continue
        for f in FUELS:
            d = change(getattr(a.prices[town], f), getattr(b.prices[town], f))
            if d:
                moves.append((abs(d), b.start, f, getattr(a.prices[town], f), getattr(b.prices[town], f), d))
    moves.sort(key=lambda x: (-x[0], x[1]))
    return moves[:n]


def towns_now(p: Period, ref: str = "Nairobi"):
    base = p.prices.get(ref)
    rows = []
    for town, t in sorted(p.prices.items()):
        rows.append({"town": town, **{f: getattr(t, f) for f in FUELS},
                     "vs_ref": change(base.petrol if base else None, t.petrol)})
    return rows

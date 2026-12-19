"""The data files in data/, and how new readings are merged into them.

EPRA's page only keeps about two years, so this repository is the archive: rows are added and corrected, never
deleted. Every update is checked before anything is written, and every change is listed in data/updates.md.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .sources import CPI_SERIES, PumpPrice, town_name

PRICE_COLUMNS = ["start", "end", "town", "petrol", "diesel", "kerosene"]
CPI_COLUMNS = ["month", *CPI_SERIES]


class CheckFailed(Exception):
    """The merged data fails a check, so nothing is written."""


# ---- reading and writing ----

def read_prices(path: Path) -> dict[tuple[date, str], PumpPrice]:
    if not path.exists():
        return {}
    out = {}
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            num = lambda k: float(r[k]) if r[k] else None  # noqa: E731
            p = PumpPrice(date.fromisoformat(r["start"]), date.fromisoformat(r["end"]), town_name(r["town"]),
                          num("petrol"), num("diesel"), num("kerosene"))
            out[(p.start, p.town)] = p
    return out


def prices_csv(prices: dict[tuple[date, str], PumpPrice]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(PRICE_COLUMNS)
    for p in sorted(prices.values(), key=lambda p: (p.start, p.town)):
        fmt = lambda v: "" if v is None else f"{v:.2f}"  # noqa: E731
        w.writerow([p.start.isoformat(), p.end.isoformat(), p.town, fmt(p.petrol), fmt(p.diesel), fmt(p.kerosene)])
    return buf.getvalue()


def read_cpi(path: Path) -> dict[str, dict[str, float]]:
    """{"2026-09": {"cpi_index": 156.47, "inflation": 6.76, ...}}"""
    if not path.exists():
        return {}
    out = {}
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out[r["month"]] = {k: float(v) for k, v in r.items() if k != "month" and v}
    return out


def cpi_csv(cpi: dict[str, dict[str, float]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CPI_COLUMNS)
    for month in sorted(cpi):
        row = cpi[month]
        w.writerow([month, *[("" if k not in row else (f"{row[k]:.3f}" if k == "cpi_index" else f"{row[k]:.2f}"))
                             for k in CPI_SERIES]])
    return buf.getvalue()


# ---- merging ----

@dataclass
class Changes:
    added: list[PumpPrice] = field(default_factory=list)
    corrected: list[tuple[PumpPrice, PumpPrice]] = field(default_factory=list)  # (before, after)
    months_added: list[str] = field(default_factory=list)
    months_revised: list[str] = field(default_factory=list)

    def __bool__(self):
        return bool(self.added or self.corrected or self.months_added or self.months_revised)

    def summary(self) -> list[str]:
        lines = []
        periods = sorted({(p.start, p.end) for p in self.added})
        if len(periods) > 3:
            first, last = periods[0], periods[-1]
            lines.append(f"Added {len(self.added):,} pump prices for {len(periods)} periods, "
                         f"{first[0].day} {first[0]:%b %Y} to {last[1].day} {last[1]:%b %Y}.")
        else:
            for start, end in periods:
                n = sum(1 for p in self.added if p.start == start)
                lines.append(f"Added pump prices for {n} towns, {start.day} {start:%b %Y} to {end.day} {end:%b %Y}.")
        if self.corrected:
            towns = sorted({after.town for _, after in self.corrected})
            lines.append(f"EPRA corrected {len(self.corrected)} earlier prices ({', '.join(towns[:5])}"
                         f"{' and others' if len(towns) > 5 else ''}).")
        if self.months_added:
            m = self.months_added
            lines.append(f"Added consumer prices for {', '.join(m)}." if len(m) <= 4
                         else f"Added consumer prices for {len(m)} months, {m[0]} to {m[-1]}.")
        if self.months_revised:
            m = self.months_revised
            lines.append(f"The IMF revised consumer prices for {', '.join(m)}." if len(m) <= 6
                         else f"The IMF revised consumer prices for {len(m)} months, {m[0]} to {m[-1]}.")
        return lines


def merge_prices(old: dict, new: list[PumpPrice], changes: Changes) -> dict:
    merged = dict(old)
    for p in new:
        key = (p.start, p.town)
        before = merged.get(key)
        if before is None:
            changes.added.append(p)
        elif before != p:
            changes.corrected.append((before, p))
        merged[key] = p
    return merged


def merge_cpi(old: dict, new: dict[str, dict[str, float]], changes: Changes) -> dict:
    merged = {m: dict(v) for m, v in old.items()}
    for series, values in new.items():
        for month, value in values.items():
            row = merged.setdefault(month, {})
            if month not in old and month not in changes.months_added:
                changes.months_added.append(month)
            elif series in row and abs(row[series] - value) > 0.005 and month not in changes.months_revised \
                    and month not in changes.months_added:
                changes.months_revised.append(month)
            row[series] = round(value, 3 if series == "cpi_index" else 2)
    changes.months_added.sort()
    changes.months_revised.sort()
    return merged


# ---- checks ----

def check_prices(prices: dict[tuple[date, str], PumpPrice]) -> list[str]:
    problems = []
    periods: dict[date, list[PumpPrice]] = {}
    for p in prices.values():
        periods.setdefault(p.start, []).append(p)
        for name in ("petrol", "diesel", "kerosene"):
            v = getattr(p, name)
            if v is not None and not 50 <= v <= 500:
                problems.append(f"{p.town}, {p.start}: {name} at KES {v} is outside 50 to 500")
        days = (p.end - p.start).days
        if not 20 <= days <= 40:
            problems.append(f"{p.town}, {p.start}: a pricing period of {days} days")
    nairobi = []
    for start, rows in sorted(periods.items()):
        if len(rows) < 20:
            problems.append(f"{start}: only {len(rows)} towns")
        n = next((r for r in rows if r.town == "Nairobi"), None)
        if n is None:
            problems.append(f"{start}: no price for Nairobi")
        else:
            nairobi.append(n)
    for a, b in zip(nairobi, nairobi[1:]):
        for name in ("petrol", "diesel", "kerosene"):
            x, y = getattr(a, name), getattr(b, name)
            if x and y and abs(y - x) > 60:
                problems.append(f"Nairobi {name} moved from {x} to {y} between {a.start} and {b.start}")
        # A period that starts before the previous one ends is a mid-period revision (EPRA reissued prices on
        # 16 April 2026, a day after the April list). That's allowed; see effective_periods.
    return problems


def effective_periods(prices: dict[tuple[date, str], PumpPrice]) -> list[tuple[date, date, date]]:
    """(start, announced end, last day actually in force) for every period, oldest first.

    A period is in force until the next one starts. That's usually its announced end, but a revision cuts it short
    and a late review stretches it (the period announced for 15 April to 14 May 2026 was replaced the next day, and
    the following one only started on 19 May).
    """
    spans = sorted({(p.start, p.end) for p in prices.values()})
    out = []
    for i, (start, end) in enumerate(spans):
        last = spans[i + 1][0] - timedelta(days=1) if i + 1 < len(spans) else end
        out.append((start, end, last))
    return out


def check_cpi(cpi: dict[str, dict[str, float]]) -> list[str]:
    problems = []
    months = sorted(cpi)
    for m in months:
        row = cpi[m]
        for k, v in row.items():
            if k.endswith("inflation") and not -30 <= v <= 60:
                problems.append(f"{m}: {k} of {v}% is implausible")
            if k == "cpi_index" and not 10 <= v <= 1000:
                problems.append(f"{m}: an index of {v}")
    for a, b in zip(months, months[1:]):
        ya, ma = map(int, a.split("-"))
        yb, mb = map(int, b.split("-"))
        if (yb * 12 + mb) - (ya * 12 + ma) != 1:
            problems.append(f"a gap in consumer prices between {a} and {b}")
    return problems


def update_log(path: Path, today: date, lines: list[str]) -> None:
    head = "# Data updates\n\nWhat each automatic update added or changed, newest first.\n"
    old = path.read_text(encoding="utf-8") if path.exists() else head
    body = old[len(head):] if old.startswith(head) else old
    entry = f"\n## {today.isoformat()}\n\n" + "".join(f"- {line}\n" for line in lines)
    path.write_text(head + entry + body, encoding="utf-8")

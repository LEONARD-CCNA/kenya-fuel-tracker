"""python -m fueltracker update | build | check

update  fetch EPRA and the IMF, merge into data/, check it, log what changed, rebuild the site
build   rebuild the site in docs/ from data/
check   run the data checks on data/ without fetching anything
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from . import sources, store

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


def expected_start(today: date) -> date:
    """The start of the pricing period that should be out by today: the 15th of this month, or of last month."""
    if today.day >= 15:
        return date(today.year, today.month, 15)
    return date(today.year - (today.month == 1), 12 if today.month == 1 else today.month - 1, 15)


def epra_status(prices: dict, today: date) -> tuple[bool, bool]:
    """(due, overdue): a new price list is due if the latest stored period starts before the expected one, and
    overdue three days after that. EPRA sometimes starts a period late (19 May 2026), so due is checked daily."""
    latest = max((start for start, _ in prices), default=None)
    expected = expected_start(today)
    due = latest is None or latest < expected
    return due, due and (today - expected).days >= 3


def cpi_overdue(cpi: dict, today: date) -> bool:
    """The IMF lags by a few months; more than five months behind means something's wrong."""
    if not cpi:
        return True
    y, m = map(int, max(cpi).split("-"))
    return (today.year * 12 + today.month) - (y * 12 + m) > 5


def update(today: date | None = None, root: Path = ROOT, force: bool = False) -> int:
    """Fetches what's due, merges, checks and saves. Returns 1 only if a source failed and its data is now overdue,
    so a server that turns one visit away doesn't raise an alarm; whatever did work is saved either way."""
    data = root / "data"
    data.mkdir(exist_ok=True)
    today = today or date.today()
    changes = store.Changes()
    failed, alarms = [], []
    meta_path = data / "sources.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    weekly = today.weekday() == 0  # a Monday look catches corrections and revisions

    old_prices = store.read_prices(data / "pump_prices.csv")
    due, overdue = epra_status(old_prices, today)
    if force or due or weekly:
        try:
            fresh = sources.fetch_epra()
            found = store.Changes()
            prices = store.merge_prices(old_prices, fresh, found)
            problems = store.check_prices(prices)
            if problems:
                raise store.CheckFailed("EPRA data failed its checks:\n  " + "\n  ".join(problems[:20]))
            if found:
                (data / "pump_prices.csv").write_text(store.prices_csv(prices), encoding="utf-8")
                changes.added, changes.corrected = found.added, found.corrected
                meta["epra"] = {"url": sources.EPRA_URL, "updated": now, "rows_on_page": len(fresh),
                                "periods_on_page": len({p.start for p in fresh})}
            print(f"EPRA: {len(fresh)} rows read, {len(found.added)} new, {len(found.corrected)} corrected")
            if due and not found.added:
                print("EPRA: the new price list isn't out yet")
        except (sources.SourceError, store.CheckFailed) as err:
            failed.append(f"EPRA: {err}")
            if overdue or isinstance(err, store.CheckFailed):
                alarms.append("EPRA")
    else:
        print("EPRA: nothing due today")

    old_cpi = store.read_cpi(data / "cpi.csv")
    if force or today.day == 1 or weekly or not old_cpi:
        try:
            found = store.Changes()
            cpi = store.merge_cpi(old_cpi, sources.fetch_cpi(), found)
            problems = store.check_cpi(cpi)
            if problems:
                raise store.CheckFailed("CPI data failed its checks:\n  " + "\n  ".join(problems[:20]))
            if found:
                (data / "cpi.csv").write_text(store.cpi_csv(cpi), encoding="utf-8")
                changes.months_added, changes.months_revised = found.months_added, found.months_revised
                meta["imf_cpi"] = {"url": sources.IMF_URL.split("{")[0], "series": sources.CPI_SERIES,
                                   "updated": now, "latest_month": max(cpi)}
            print(f"IMF: {len(cpi)} months, {len(found.months_added)} new, {len(found.months_revised)} revised")
        except (sources.SourceError, store.CheckFailed) as err:
            failed.append(f"IMF: {err}")
            if cpi_overdue(old_cpi, today) or isinstance(err, store.CheckFailed):
                alarms.append("IMF")
    else:
        print("IMF: nothing due today")

    if changes:
        meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        store.update_log(data / "updates.md", today, changes.summary())
        (root / ".update-summary").write_text("\n".join(changes.summary()) + "\n", encoding="utf-8")
    for line in changes.summary() or ["Nothing new."]:
        print(line)
    for f in failed:
        print(f"{'FAILED' if f.split(':')[0] in alarms else 'Not this time'}: {f}", file=sys.stderr)
    return 1 if alarms else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fueltracker")
    p.add_argument("command", choices=["update", "build", "check"])
    p.add_argument("--force", action="store_true", help="with update: fetch every source, due or not")
    args = p.parse_args(argv)
    if args.command == "update":
        code = update(force=args.force)
        from .site import build
        build(ROOT)
        return code
    if args.command == "build":
        from .site import build
        build(ROOT)
        return 0
    problems = store.check_prices(store.read_prices(DATA / "pump_prices.csv")) + \
        store.check_cpi(store.read_cpi(DATA / "cpi.csv"))
    for line in problems:
        print(line)
    print(f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

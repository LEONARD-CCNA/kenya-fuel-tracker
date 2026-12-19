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


def update(today: date | None = None, root: Path = ROOT) -> int:
    """Returns 0 when everything worked, 1 when a source failed (what did work is still saved)."""
    data = root / "data"
    data.mkdir(exist_ok=True)
    today = today or date.today()
    changes = store.Changes()
    failed = []
    meta_path = data / "sources.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    try:
        fresh = sources.fetch_epra()
        found = store.Changes()
        prices = store.merge_prices(store.read_prices(data / "pump_prices.csv"), fresh, found)
        problems = store.check_prices(prices)
        if problems:
            raise store.CheckFailed("EPRA data failed its checks:\n  " + "\n  ".join(problems[:20]))
        (data / "pump_prices.csv").write_text(store.prices_csv(prices), encoding="utf-8")
        changes.added, changes.corrected = found.added, found.corrected
        meta["epra"] = {"url": sources.EPRA_URL, "fetched": now, "rows_on_page": len(fresh),
                        "periods_on_page": len({p.start for p in fresh})}
        print(f"EPRA: {len(fresh)} rows read, {len(found.added)} new, {len(found.corrected)} corrected")
    except (sources.SourceError, store.CheckFailed) as err:
        failed.append(f"EPRA: {err}")

    try:
        found = store.Changes()
        cpi = store.merge_cpi(store.read_cpi(data / "cpi.csv"), sources.fetch_cpi(), found)
        problems = store.check_cpi(cpi)
        if problems:
            raise store.CheckFailed("CPI data failed its checks:\n  " + "\n  ".join(problems[:20]))
        (data / "cpi.csv").write_text(store.cpi_csv(cpi), encoding="utf-8")
        changes.months_added, changes.months_revised = found.months_added, found.months_revised
        meta["imf_cpi"] = {"url": sources.IMF_URL.split("{")[0], "series": sources.CPI_SERIES, "fetched": now,
                           "latest_month": max(cpi)}
        print(f"IMF: {len(cpi)} months, {len(found.months_added)} new, {len(found.months_revised)} revised")
    except (sources.SourceError, store.CheckFailed) as err:
        failed.append(f"IMF: {err}")

    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if changes:
        store.update_log(data / "updates.md", today, changes.summary())
        (root / ".update-summary").write_text("\n".join(changes.summary()) + "\n", encoding="utf-8")
    for line in changes.summary() or ["Nothing new."]:
        print(line)
    for f in failed:
        print(f"FAILED {f}", file=sys.stderr)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fueltracker")
    p.add_argument("command", choices=["update", "build", "check"])
    args = p.parse_args(argv)
    if args.command == "update":
        code = update()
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

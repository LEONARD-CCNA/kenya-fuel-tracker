from datetime import date

from conftest import period, towns

from fueltracker import store
from fueltracker.sources import PumpPrice


def as_dict(rows):
    return {(p.start, p.town): p for p in rows}


def test_new_rows_are_added_and_old_ones_kept(tmp_path):
    old = as_dict(period(date(2025, 1, 15), towns()))
    ch = store.Changes()
    merged = store.merge_prices(old, period(date(2025, 2, 15), towns(base=185)), ch)
    assert len(merged) == len(old) * 2  # January stays even though the page no longer shows it
    assert len(ch.added) == len(old) and not ch.corrected
    f = tmp_path / "p.csv"
    f.write_text(store.prices_csv(merged))
    assert store.read_prices(f) == merged


def test_corrections_are_recorded():
    old = as_dict(period(date(2025, 1, 15), towns()))
    fixed = period(date(2025, 1, 15), towns(Nairobi=(181.0, 168.0, 150.0)))
    ch = store.Changes()
    store.merge_prices(old, fixed, ch)
    assert [after.town for _, after in ch.corrected] == ["Nairobi"]
    assert any("corrected 1 earlier price" in line for line in ch.summary())


def test_checks_catch_bad_data():
    good = as_dict(period(date(2025, 1, 15), towns()) + period(date(2025, 2, 15), towns(base=182)))
    assert store.check_prices(good) == []
    bad = dict(good)
    bad[(date(2025, 2, 15), "Nairobi")] = PumpPrice(date(2025, 2, 15), date(2025, 3, 17), "Nairobi", 1820.0, 170.0, 150.0)
    problems = store.check_prices(bad)
    assert any("outside 50 to 500" in p for p in problems)
    assert any("Nairobi petrol moved" in p for p in problems)
    no_nairobi = {k: v for k, v in good.items() if not (k[0] == date(2025, 2, 15) and k[1] == "Nairobi")}
    assert any("no price for Nairobi" in p for p in store.check_prices(no_nairobi))
    few = as_dict(period(date(2025, 3, 15), towns(n=3)))
    assert any("only 4 towns" in p for p in store.check_prices(few))


def test_revisions_and_late_reviews():
    rows = (period(date(2026, 3, 15), towns()) + period(date(2026, 4, 15), towns(base=207)) +
            period(date(2026, 4, 16), towns(base=197), days=28) + period(date(2026, 5, 19), towns(base=214), days=26))
    prices = as_dict(rows)
    assert store.check_prices(prices) == []  # a revision is allowed
    spans = store.effective_periods(prices)
    assert spans[1] == (date(2026, 4, 15), date(2026, 5, 15), date(2026, 4, 15))   # replaced the next day
    assert spans[2] == (date(2026, 4, 16), date(2026, 5, 14), date(2026, 5, 18))   # stretched by a late review


def test_cpi_merge_tracks_new_and_revised_months(tmp_path):
    old = {"2026-07": {"cpi_index": 155.2, "inflation": 6.49}}
    ch = store.Changes()
    merged = store.merge_cpi(old, {"cpi_index": {"2026-07": 155.3, "2026-08": 155.85},
                                   "inflation": {"2026-07": 6.49, "2026-08": 6.59}}, ch)
    assert ch.months_added == ["2026-08"] and ch.months_revised == ["2026-07"]
    f = tmp_path / "c.csv"
    f.write_text(store.cpi_csv(merged))
    assert store.read_cpi(f)["2026-08"] == {"cpi_index": 155.85, "inflation": 6.59}
    assert store.check_cpi(merged) == []
    merged["2026-10"] = {"inflation": 6.8}
    assert any("gap" in p for p in store.check_cpi(merged))
    assert any("implausible" in p for p in store.check_cpi({"2026-01": {"inflation": 400}}))


def test_update_log_puts_the_newest_first(tmp_path):
    log = tmp_path / "updates.md"
    store.update_log(log, date(2026, 11, 15), ["First."])
    store.update_log(log, date(2026, 12, 15), ["Second."])
    text = log.read_text()
    assert text.startswith("# Data updates")
    assert text.index("2026-12-15") < text.index("2026-11-15")

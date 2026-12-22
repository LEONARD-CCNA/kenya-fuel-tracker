from datetime import date

from conftest import period, towns

from fueltracker import cli, site, sources


def test_the_page_is_built_and_escapes_what_it_reads(tmp_path, monkeypatch):
    rows = (period(date(2025, 11, 15), towns()) + period(date(2025, 12, 15), towns(base=184)) +
            period(date(2026, 4, 15), towns(base=207)) + period(date(2026, 4, 16), towns(base=197), days=28) +
            period(date(2026, 5, 19), towns(base=214, **{"<script>alert(1)</script>": (215.0, 216.0, 190.0)}), days=26))
    cpi = {"cpi_index": {f"2025-{m:02d}": 150 + m * 0.4 for m in range(1, 13)} | {"2026-01": 155.0},
           "inflation": {f"2025-{m:02d}": 4.0 + m * 0.1 for m in range(1, 13)} | {"2026-01": 5.3}}
    monkeypatch.setattr(sources, "fetch_epra", lambda: rows)
    monkeypatch.setattr(sources, "fetch_cpi", lambda: cpi)
    cli.update(date(2026, 5, 19), root=tmp_path)
    page = site.build(tmp_path).read_text(encoding="utf-8")
    assert "Nairobi, 19 May 2026 to 14 Jun 2026" in page
    assert "<script>alert(1)</script>" not in page  # the town table is JSON with </ escaped
    assert "replaced the next day" in page
    assert "late review" in page
    assert (tmp_path / "docs" / "data" / "pump_prices.csv").exists()
    assert "http://" not in page and "<script src" not in page  # nothing loaded from elsewhere


def test_latest_json_has_every_town_with_its_change():
    prices = {(p.start, p.town): p for p in period(date(2025, 11, 15), towns(base=180)) + period(date(2025, 12, 15), towns(base=184))}
    prices.pop((date(2025, 11, 15), "Nairobi"))  # a town that wasn't in the list before has no change to show
    out = site.latest(prices)
    assert out["period"]["start"] == "2025-12-15" and out["previous_period"]["start"] == "2025-11-15"
    assert out["towns"]["Nairobi"]["petrol"]["change"] is None
    other = next(t for t in out["towns"] if t != "Nairobi")
    assert out["towns"][other]["petrol"]["change"] == 4.0
    assert site.latest({}) == {"period": None, "towns": {}}

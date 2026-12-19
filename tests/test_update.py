from datetime import date

from conftest import period, towns

from fueltracker import cli, sources


def fake_sources(monkeypatch, epra=None, cpi=None):
    def fetch_epra():
        if isinstance(epra, Exception):
            raise epra
        return epra

    def fetch_cpi():
        if isinstance(cpi, Exception):
            raise cpi
        return cpi

    monkeypatch.setattr(sources, "fetch_epra", fetch_epra)
    monkeypatch.setattr(sources, "fetch_cpi", fetch_cpi)


CPI = {"cpi_index": {"2026-08": 155.85, "2026-09": 156.47}, "inflation": {"2026-08": 6.59, "2026-09": 6.76}}


def test_a_full_update(tmp_path, monkeypatch):
    fake_sources(monkeypatch, period(date(2026, 11, 15), towns()) + period(date(2026, 12, 15), towns(base=184)), CPI)
    assert cli.update(date(2026, 12, 15), root=tmp_path) == 0
    data = tmp_path / "data"
    assert (data / "pump_prices.csv").read_text().count("Nairobi") == 2
    assert "2026-09,156.470,6.76" in (data / "cpi.csv").read_text()
    log = (data / "updates.md").read_text()
    assert "Added pump prices for 26 towns, 15 Dec 2026 to 14 Jan 2027." in log
    # A second run with nothing new changes nothing and logs nothing.
    before = log
    assert cli.update(date(2026, 12, 16), root=tmp_path) == 0
    assert (data / "updates.md").read_text() == before


def test_one_source_failing_keeps_the_other(tmp_path, monkeypatch):
    fake_sources(monkeypatch, sources.SourceError("couldn't fetch: HTTP Error 403"), CPI)
    assert cli.update(date(2026, 12, 15), root=tmp_path) == 1
    assert not (tmp_path / "data" / "pump_prices.csv").exists()
    assert (tmp_path / "data" / "cpi.csv").exists()
    log = (tmp_path / "data" / "updates.md").read_text()
    assert "pump prices" not in log  # only what was saved is logged


def test_data_that_fails_its_checks_is_not_saved(tmp_path, monkeypatch):
    fake_sources(monkeypatch, period(date(2026, 12, 15), towns(Nairobi=(2239.6, 224.76, 195.24))), CPI)
    assert cli.update(date(2026, 12, 15), root=tmp_path) == 1
    assert not (tmp_path / "data" / "pump_prices.csv").exists()

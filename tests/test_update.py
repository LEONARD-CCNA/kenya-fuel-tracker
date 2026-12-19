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
    # Turned away on the day prices are due: not an alarm yet, the next daily run tries again.
    assert cli.update(date(2026, 12, 15), root=tmp_path) == 0
    assert not (tmp_path / "data" / "pump_prices.csv").exists()
    assert (tmp_path / "data" / "cpi.csv").exists()
    log = (tmp_path / "data" / "updates.md").read_text()
    assert "pump prices" not in log  # only what was saved is logged


def test_data_that_fails_its_checks_is_not_saved(tmp_path, monkeypatch):
    fake_sources(monkeypatch, period(date(2026, 12, 15), towns(Nairobi=(2239.6, 224.76, 195.24))), CPI)
    assert cli.update(date(2026, 12, 15), root=tmp_path) == 1
    assert not (tmp_path / "data" / "pump_prices.csv").exists()


def test_an_alarm_only_once_prices_are_overdue(tmp_path, monkeypatch):
    fake_sources(monkeypatch, period(date(2026, 11, 15), towns()), CPI)
    cli.update(date(2026, 11, 20), root=tmp_path)
    fake_sources(monkeypatch, sources.SourceError("HTTP Error 403"), CPI)
    assert cli.update(date(2026, 12, 16), root=tmp_path) == 0
    assert cli.update(date(2026, 12, 18), root=tmp_path) == 1


def test_nothing_is_fetched_when_nothing_is_due(tmp_path, monkeypatch):
    fake_sources(monkeypatch, period(date(2026, 12, 15), towns()), CPI)
    cli.update(date(2026, 12, 15), root=tmp_path)
    fake_sources(monkeypatch, AssertionError("EPRA was fetched"), AssertionError("the IMF was fetched"))
    assert cli.update(date(2026, 12, 23), root=tmp_path) == 0   # a Wednesday, prices already in
    with __import__("pytest").raises(AssertionError, match="EPRA was fetched"):
        cli.update(date(2026, 12, 21), root=tmp_path)           # but a Monday looks for corrections


def test_due_and_overdue():
    assert cli.expected_start(date(2026, 12, 14)) == date(2026, 11, 15)
    assert cli.expected_start(date(2026, 12, 15)) == date(2026, 12, 15)
    assert cli.expected_start(date(2027, 1, 3)) == date(2026, 12, 15)
    nov = {(date(2026, 11, 15), "Nairobi"): None}
    assert cli.epra_status(nov, date(2026, 12, 14)) == (False, False)
    assert cli.epra_status(nov, date(2026, 12, 15)) == (True, False)
    assert cli.epra_status(nov, date(2026, 12, 18)) == (True, True)
    late = {(date(2026, 5, 19), "Nairobi"): None}   # a late review still counts as this month's list
    assert cli.epra_status(late, date(2026, 5, 25)) == (False, False)
    assert cli.cpi_overdue({"2026-09": {}}, date(2026, 12, 19)) is False
    assert cli.cpi_overdue({"2026-05": {}}, date(2026, 12, 19)) is True

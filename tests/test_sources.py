import urllib.error
from datetime import date

import pytest

from fueltracker import sources
from fueltracker.sources import SourceError, parse_epra, parse_sdmx


def test_reads_epras_table(fixtures):
    rows = parse_epra((fixtures / "epra_pump_prices.html").read_text())
    assert len(rows) == 6  # the layout table before it is ignored
    nairobi = rows[1]
    assert (nairobi.start, nairobi.end, nairobi.town) == (date(2026, 12, 15), date(2027, 1, 14), "Nairobi")
    assert (nairobi.petrol, nairobi.diesel, nairobi.kerosene) == (223.96, 224.76, 195.24)


def test_a_changed_page_is_refused_rather_than_misread(fixtures):
    html = (fixtures / "epra_pump_prices.html").read_text()
    with pytest.raises(SourceError, match="columns changed"):
        parse_epra(html.replace(">Diesel (AGO)<", ">Gas oil<"))
    with pytest.raises(SourceError, match="no pump-price table"):
        parse_epra(html.replace('id="datatable"', 'id="prices"'))
    with pytest.raises(SourceError, match="isn't a price"):
        parse_epra(html.replace("223.96", "22three"))
    with pytest.raises(SourceError, match="isn't a date"):
        parse_epra(html.replace("15-12-2026", "Dec 15"))


def test_town_names_are_tidied(fixtures):
    html = (fixtures / "epra_pump_prices.html").read_text().replace(">Garsen ", ">  GARSEN \n")
    assert parse_epra(html)[0].town == "Garsen"
    assert sources.town_name("MOI'S  BRIDGE") == sources.town_name("Moi's Bridge") == "Moi's Bridge"


def test_reads_imf_sdmx(fixtures):
    values = parse_sdmx((fixtures / "imf_cpi_index.xml").read_bytes())
    assert values == {"2026-07": 155.2, "2026-08": 155.85, "2026-09": 156.47}  # NaN is skipped
    with pytest.raises(SourceError, match="isn't XML"):
        parse_sdmx(b"<html>Service unavailable")


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_waits_and_tries_again_when_turned_away(monkeypatch):
    answers = [urllib.error.HTTPError("u", 403, "Forbidden", {}, None), FakeResponse(b"ok")]
    seen = {}

    def urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    waits = []
    monkeypatch.setattr(sources.urllib.request, "urlopen", urlopen)
    assert sources.fetch("https://example.org/x", waits=(60, 300), sleep=waits.append) == b"ok"
    assert waits == [60]
    assert seen["ua"].startswith("kenya-fuel-tracker/")  # honest about what it is, every time


def test_fetch_gives_up_politely(monkeypatch):
    def urlopen(req, timeout):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)

    waits = []
    monkeypatch.setattr(sources.urllib.request, "urlopen", urlopen)
    with pytest.raises(SourceError, match="403"):
        sources.fetch("https://example.org/x", waits=(60, 300), sleep=waits.append)
    assert waits == [60, 300]


def test_a_missing_page_is_not_retried(monkeypatch):
    calls = []

    def urlopen(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError("u", 404, "Not Found", {}, None)

    monkeypatch.setattr(sources.urllib.request, "urlopen", urlopen)
    with pytest.raises(SourceError, match="404"):
        sources.fetch("https://example.org/x", waits=(60,), sleep=lambda s: None)
    assert len(calls) == 1


def test_robots_txt_is_respected(monkeypatch):
    monkeypatch.setattr(sources, "fetch", lambda url, **k: b"User-agent: *\nDisallow: /pump-prices\n")
    assert not sources.allowed("https://www.epra.go.ke/pump-prices")
    monkeypatch.setattr(sources, "fetch", lambda url, **k: b"User-agent: *\nDisallow: /admin\n")
    assert sources.allowed("https://www.epra.go.ke/pump-prices")

    def broken(url, **k):
        raise SourceError("no robots.txt")

    monkeypatch.setattr(sources, "fetch", broken)
    assert sources.allowed("https://www.epra.go.ke/pump-prices")

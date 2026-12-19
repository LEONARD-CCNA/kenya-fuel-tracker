"""Where the numbers come from, and how they're read.

EPRA (Energy and Petroleum Regulatory Authority) sets the maximum pump price in every town on the 14th of each month,
for the 30 days from the 15th. Its pump-prices page holds one HTML table of every town and period it still shows.

The consumer price index comes from the IMF's data API, which republishes the Kenya National Bureau of Statistics'
monthly CPI. The Central Bank's own inflation page sits behind a bot check, which this project doesn't try to get past.
"""

from __future__ import annotations

import re
import string
import time
import urllib.error
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser

USER_AGENT = "kenya-fuel-tracker/1.0 (+https://github.com/LEONARD-CCNA/kenya-fuel-tracker)"
EPRA_URL = "https://www.epra.go.ke/pump-prices"
IMF_URL = "https://api.imf.org/external/sdmx/2.1/data/IMF.STA,CPI/{key}?startPeriod={start}"

# Series in the IMF's CPI dataset: country.index type.COICOP group.transformation.frequency
CPI_SERIES = {
    "cpi_index": "KEN.CPI._T.IX.M",                       # all items, February 2019 = 100
    "inflation": "KEN.CPI._T.YOY_PCH_PA_PT.M",            # all items, % change on a year before
    "food_inflation": "KEN.CPI.CP01.YOY_PCH_PA_PT.M",     # food and non-alcoholic drinks
    "housing_inflation": "KEN.CPI.CP04.YOY_PCH_PA_PT.M",  # housing, water, electricity, gas and other fuels
    "transport_inflation": "KEN.CPI.CP07.YOY_PCH_PA_PT.M",
}


class SourceError(Exception):
    """A source couldn't be read, or what it sent doesn't look right. Nothing is saved when this happens."""


RETRY_WAITS = (60, 300)  # seconds before the second and third tries


def fetch(url: str, timeout: int = 90, waits: tuple[int, ...] = RETRY_WAITS, sleep=time.sleep) -> bytes:
    """Fetches a URL, trying again after a pause if the server is busy or turns the request away for a while.

    EPRA's firewall sometimes answers 403 to a visit that works a few minutes later. Waiting and asking again is
    the polite fix; the request is never disguised as something it isn't.
    """
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    last = None
    for attempt in range(len(waits) + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as err:
            last = err
            if err.code not in (403, 429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last = err
        if attempt < len(waits):
            print(f"  {url}: {last}; trying again in {waits[attempt]} s")
            sleep(waits[attempt])
    raise SourceError(f"couldn't fetch {url}: {last}")


def allowed(url: str) -> bool:
    """Respects the site's robots.txt. If robots.txt can't be read, the page is treated as allowed, as browsers do."""
    root = re.match(r"https?://[^/]+", url).group(0)
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.parse(fetch(root + "/robots.txt", timeout=30, waits=()).decode("utf-8", "replace").splitlines())
    except SourceError:
        return True
    return rp.can_fetch(USER_AGENT, url)


# ---- EPRA ----

@dataclass(frozen=True)
class PumpPrice:
    start: date
    end: date
    town: str
    petrol: float | None
    diesel: float | None
    kerosene: float | None


class _TableReader(HTMLParser):
    """Collects the text of every cell in the table with id="datatable", row by row."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0          # how many tables deep we are inside the one we want
        self.rows: list[list[str]] = []
        self.header: list[str] = []
        self._cell: list[str] | None = None
        self._row: list[str] | None = None
        self._in_head = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            if self.depth or a.get("id") == "datatable":
                self.depth += 1
            return
        if not self.depth:
            return
        if tag == "thead":
            self._in_head = True
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "table":
            self.depth -= 1
        elif tag == "thead":
            self._in_head = False
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._in_head:
                self.header = self._row
            elif self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


EXPECTED_HEADER = ["From", "To", "Town", "Super (PMS)", "Diesel (AGO)", "Kerosene (IK)"]


def _price(text: str) -> float | None:
    text = text.replace(",", "").strip()
    if not text or text in ("-", "N/A", "n/a"):
        return None
    try:
        return round(float(text), 2)
    except ValueError as err:
        raise SourceError(f"'{text}' isn't a price") from err


def _date(text: str) -> date:
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    raise SourceError(f"'{text}' isn't a date")


def town_name(raw: str) -> str:
    """One spelling per town whatever the case on the page: "MOI'S  BRIDGE" and "Moi's Bridge" both become
    "Moi's Bridge" (str.title would give "Moi'S Bridge")."""
    return string.capwords(re.sub(r"\s+", " ", raw).strip())


def parse_epra(html: str) -> list[PumpPrice]:
    reader = _TableReader()
    reader.feed(html)
    if not reader.header:
        raise SourceError("EPRA's page has no pump-price table; the page may have changed")
    if reader.header[: len(EXPECTED_HEADER)] != EXPECTED_HEADER:
        raise SourceError(f"EPRA's table columns changed: {reader.header}")
    out = []
    for row in reader.rows:
        if len(row) < 6:
            raise SourceError(f"a row has {len(row)} cells, expected 6: {row}")
        start, end, town = _date(row[0]), _date(row[1]), town_name(row[2])
        out.append(PumpPrice(start, end, town, _price(row[3]), _price(row[4]), _price(row[5])))
    if not out:
        raise SourceError("EPRA's table is empty")
    return out


def fetch_epra() -> list[PumpPrice]:
    if not allowed(EPRA_URL):
        raise SourceError("EPRA's robots.txt asks automated tools not to read the pump-prices page")
    return parse_epra(fetch(EPRA_URL).decode("utf-8", "replace"))


# ---- IMF ----

def parse_sdmx(xml: bytes | str) -> dict[str, float]:
    """Observations from an SDMX 2.1 structure-specific message, as {"2026-09": 156.47}."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as err:
        raise SourceError(f"the IMF sent something that isn't XML: {err}") from err
    values = {}
    for el in root.iter():
        if el.tag.split("}")[-1] != "Obs":
            continue
        period, value = el.get("TIME_PERIOD"), el.get("OBS_VALUE")
        if not period or value in (None, "", "NaN"):
            continue
        m = re.fullmatch(r"(\d{4})-?M(\d{2})", period)
        if not m:
            continue
        values[f"{m.group(1)}-{m.group(2)}"] = float(value)
    return values


def fetch_cpi(start: str = "2014-01") -> dict[str, dict[str, float]]:
    """{"cpi_index": {"2026-09": 156.47, ...}, "inflation": {...}, ...}"""
    out = {}
    for name, key in CPI_SERIES.items():
        values = parse_sdmx(fetch(IMF_URL.format(key=key, start=start)))
        if not values and name in ("cpi_index", "inflation"):
            raise SourceError(f"the IMF returned no data for {key}")
        out[name] = values
    return out

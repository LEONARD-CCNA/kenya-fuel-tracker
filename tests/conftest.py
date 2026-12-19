from datetime import date, timedelta
from pathlib import Path

import pytest

from fueltracker.sources import PumpPrice

FIXTURES = Path(__file__).parent / "fixtures"


def period(start: date, towns: dict[str, tuple], days: int = 30) -> list[PumpPrice]:
    end = start + timedelta(days=days)
    return [PumpPrice(start, end, t, *v) for t, v in towns.items()]


def towns(n: int = 25, base: float = 180.0, **special) -> dict[str, tuple]:
    out = {f"Town {i:02d}": (base + i * 0.1, base - 12 + i * 0.1, base - 30 + i * 0.1) for i in range(n)}
    out["Nairobi"] = (base, base - 12, base - 30)
    out.update(special)
    return out


@pytest.fixture
def fixtures():
    return FIXTURES

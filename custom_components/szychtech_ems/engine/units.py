"""Unit validation and conversion to the engine's internal units.

Internal units used everywhere in the engine:

* power: W (watts)
* energy: Wh (watt-hours)
* state of charge: % (0-100)
* energy price: currency per kWh

Unit strings are matched exactly (case-sensitive), as Home Assistant reports
them. Case matters: "mW" (milliwatt) and "MW" (megawatt) differ by 10^9, so
guessing would be dangerous. An unknown unit is an error, never a default.
"""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Final


class UnitError(ValueError):
    """A value or unit cannot be converted to the internal units."""


POWER_FACTORS: Final[dict[str, float]] = {
    "mW": 1e-3,
    "W": 1.0,
    "kW": 1e3,
    "MW": 1e6,
    "GW": 1e9,
}

ENERGY_FACTORS: Final[dict[str, float]] = {
    "mWh": 1e-3,
    "Wh": 1.0,
    "kWh": 1e3,
    "MWh": 1e6,
    "GWh": 1e9,
}

# Factor converting "<currency>/<energy unit>" to "<currency>/kWh".
PRICE_ENERGY_FACTORS: Final[dict[str, float]] = {
    "Wh": 1e3,
    "kWh": 1.0,
    "MWh": 1e-3,
}

PERCENT_UNIT: Final = "%"

_SECONDS_PER_HOUR: Final = 3600.0


def ensure_finite(value: float, what: str = "value") -> float:
    """Return ``value`` as float, rejecting NaN, infinity and non-numbers."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise UnitError(f"{what} must be a number, got {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise UnitError(f"{what} must be finite, got {value!r}")
    return result


def to_watts(value: float, unit: str) -> float:
    """Convert a power reading to W."""
    try:
        factor = POWER_FACTORS[unit]
    except KeyError:
        raise UnitError(f"unsupported power unit {unit!r}") from None
    return ensure_finite(value, "power") * factor


def to_watt_hours(value: float, unit: str) -> float:
    """Convert an energy reading to Wh."""
    try:
        factor = ENERGY_FACTORS[unit]
    except KeyError:
        raise UnitError(f"unsupported energy unit {unit!r}") from None
    return ensure_finite(value, "energy") * factor


def to_percent(value: float, unit: str = PERCENT_UNIT) -> float:
    """Validate a state of charge reading in % (0-100)."""
    if unit != PERCENT_UNIT:
        raise UnitError(f"state of charge must be in %, got {unit!r}")
    result = ensure_finite(value, "state of charge")
    if not 0.0 <= result <= 100.0:
        raise UnitError(f"state of charge must be within 0-100 %, got {result}")
    return result


def to_price_per_kwh(value: float, unit: str) -> tuple[float, str]:
    """Convert an energy price to currency per kWh.

    ``unit`` has the form "<currency>/<energy unit>", e.g. "PLN/kWh" or
    "EUR/MWh". Returns the price per kWh and the currency. Negative prices
    are valid (they happen on spot markets).
    """
    currency, sep, energy_unit = unit.partition("/")
    currency = currency.strip()
    if not sep or not currency:
        raise UnitError(f"price unit must look like 'PLN/kWh', got {unit!r}")
    try:
        factor = PRICE_ENERGY_FACTORS[energy_unit.strip()]
    except KeyError:
        raise UnitError(f"unsupported price unit {unit!r}") from None
    return ensure_finite(value, "price") * factor, currency


def _hours(duration: timedelta) -> float:
    seconds = duration.total_seconds()
    if seconds <= 0:
        raise UnitError(f"duration must be positive, got {duration}")
    return seconds / _SECONDS_PER_HOUR


def energy_wh(power_w: float, duration: timedelta) -> float:
    """Energy in Wh transferred at a constant ``power_w`` for ``duration``."""
    return ensure_finite(power_w, "power") * _hours(duration)


def average_power_w(energy: float, duration: timedelta) -> float:
    """Average power in W that transfers ``energy`` Wh in ``duration``."""
    return ensure_finite(energy, "energy") / _hours(duration)

"""Expected PV production (forecast), in Wh.

The EMS does not forecast the weather itself. In entities mode it reads the
forecast sensors that Home Assistant already has (Forecast.Solar, Solcast, ...):
the energy still expected today and the energy expected tomorrow. In the
simulation the same two numbers come from the clear-sky model of the virtual
installation. The market strategy uses them to see whether PV will refill the
battery for free, so that it does not buy energy it will get for nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from .profiles import pv_clear_sky_w
from .units import UnitError, to_watt_hours

STEP: Final = timedelta(minutes=10)
UNAVAILABLE_STATES: Final = frozenset({"unknown", "unavailable", "none", ""})


@dataclass(frozen=True, slots=True, kw_only=True)
class PvForecast:
    """Energy PV is expected to produce, None where unknown."""

    remaining_today_wh: float | None = None
    tomorrow_wh: float | None = None
    source: str = ""  # "simulation" or the entity ids it came from

    @property
    def ahead_wh(self) -> float | None:
        """Everything known to come: what is left today plus tomorrow."""
        known = [
            value
            for value in (self.remaining_today_wh, self.tomorrow_wh)
            if value is not None
        ]
        return sum(known) if known else None


def parse_energy_wh(state: str, unit: str | None) -> float | None:
    """A forecast sensor state in Wh, or None when it cannot be used.

    Missing, non-numeric, negative or unit-less values are refused: a forecast
    that cannot be trusted must not steer anything.
    """
    if state.strip().lower() in UNAVAILABLE_STATES or unit is None:
        return None
    try:
        value = float(state)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    try:
        return to_watt_hours(value, unit)
    except UnitError:
        return None


def _energy_wh(
    start: datetime, end: datetime, peak_w: float, sunrise_h: float, sunset_h: float
) -> float:
    """Clear-sky energy between two moments."""
    total = 0.0
    when = start
    while when < end:
        step = min(STEP, end - when)
        middle = when + step / 2
        total += pv_clear_sky_w(middle, peak_w, sunrise_h, sunset_h) * (
            step.total_seconds() / 3600.0
        )
        when += step
    return total


def simulated_pv_forecast(
    now: datetime, peak_w: float, sunrise_h: float, sunset_h: float
) -> PvForecast:
    """Forecast of the virtual installation: the clear-sky model, from now to
    the end of the local day, and for the whole of the next day."""
    midnight = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return PvForecast(
        remaining_today_wh=_energy_wh(now, midnight, peak_w, sunrise_h, sunset_h),
        tomorrow_wh=_energy_wh(
            midnight, midnight + timedelta(days=1), peak_w, sunrise_h, sunset_h
        ),
        source="simulation",
    )

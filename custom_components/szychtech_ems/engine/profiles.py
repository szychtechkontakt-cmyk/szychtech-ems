"""Deterministic daily profiles used by the simulator.

All functions are pure: the same local time always gives the same value.
The time passed in must already be in the installation's local time zone.
"""

from __future__ import annotations

import math
from datetime import datetime


def hour_of_day(when: datetime) -> float:
    """Fractional hour of the day, e.g. 13:30 -> 13.5."""
    return when.hour + when.minute / 60 + when.second / 3600


def pv_clear_sky_w(
    when: datetime, peak_w: float, sunrise_h: float = 6.0, sunset_h: float = 20.0
) -> float:
    """Clear-sky PV production: zero at night, peak at solar noon."""
    if peak_w <= 0 or sunset_h <= sunrise_h:
        return 0.0
    hour = hour_of_day(when)
    if not sunrise_h < hour < sunset_h:
        return 0.0
    x = (hour - sunrise_h) / (sunset_h - sunrise_h)
    return peak_w * math.pow(math.sin(math.pi * x), 1.5)


def household_load_w(when: datetime, base_w: float) -> float:
    """Household consumption: base load with morning and evening peaks."""
    if base_w <= 0:
        return 0.0
    hour = hour_of_day(when)
    morning = 0.8 * math.exp(-(((hour - 7.5) / 1.0) ** 2))
    evening = 1.5 * math.exp(-(((hour - 19.0) / 1.5) ** 2))
    return base_w * (1.0 + morning + evening)


NIGHT_PRICE_FACTOR = 0.6
PEAK_PRICE_FACTOR = 1.4


def time_of_use_factor(when: datetime) -> float:
    """Price multiplier of a simple time-of-use tariff.

    Night 22:00-06:00 is cheaper, the evening peak 17:00-21:00 is more
    expensive, the rest of the day uses the base price.
    """
    hour = hour_of_day(when)
    if hour >= 22 or hour < 6:
        return NIGHT_PRICE_FACTOR
    if 17 <= hour < 21:
        return PEAK_PRICE_FACTOR
    return 1.0


def ev_charging_w(
    when: datetime, charger_w: float, start_h: float = 18.0, end_h: float = 22.0
) -> float:
    """Charger power inside the charging window, else 0.

    The window may wrap around midnight (e.g. 22 -> 6).
    """
    if charger_w <= 0 or start_h == end_h:
        return 0.0
    hour = hour_of_day(when)
    inside = start_h <= hour < end_h if start_h < end_h else not end_h <= hour < start_h
    return charger_w if inside else 0.0

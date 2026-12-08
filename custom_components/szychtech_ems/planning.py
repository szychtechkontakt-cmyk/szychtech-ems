"""Home Assistant side of the plan: expected hours and the consumption history."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .engine.load_profile import LoadProfile, build_profile
from .engine.models import BatterySpec, GridLimits
from .engine.optimizer import Preferences, Strategy
from .engine.planner import (
    DEVICES,
    DayPlan,
    HourInput,
    Window,
    best_strategy,
    best_window,
    compare_strategies,
    cost_without_battery,
    dear_deficit_wh,
)
from .engine.profiles import pv_clear_sky_w

_LOGGER = logging.getLogger(__name__)

HORIZON_HOURS: Final = 24
HISTORY_DAYS: Final = 28
HISTORY_MAX_AGE: Final = timedelta(hours=6)


@dataclass(frozen=True, slots=True, kw_only=True)
class PlanningData:
    """Everything the plan sensors and pictures show."""

    hours: tuple[HourInput, ...]
    plan: DayPlan | None  # under the chosen strategy; None without a battery
    comparison: dict[Strategy, DayPlan]
    best: Strategy | None
    without_battery: float
    windows: dict[str, Window]
    start_soc: float | None
    load_source: str  # "simulation", "history" or "current"
    dear_deficit_wh: float | None  # for the live cost rules


def hour_starts(now: datetime, count: int = HORIZON_HOURS) -> list[datetime]:
    """Local starts of the current hour and the ones after it. Counted in UTC,
    so the change to and from summer time neither repeats nor skips an hour."""
    first = dt_util.as_utc(now).replace(minute=0, second=0, microsecond=0)
    return [dt_util.as_local(first + timedelta(hours=i)) for i in range(count)]


def _daylight(hass: HomeAssistant, day: date) -> tuple[float, float]:
    """Local sunrise and sunset as decimal hours (6-18 if the sun gives none)."""
    result = []
    for event, fallback in (("sunrise", 6.0), ("sunset", 18.0)):
        moment = get_astral_event_date(hass, event, day)
        if moment is None:
            result.append(fallback)
            continue
        local = dt_util.as_local(moment)
        result.append(local.hour + local.minute / 60)
    return result[0], result[1]


def forecast_pv(
    hass: HomeAssistant,
    starts: list[datetime],
    energy_by_day: dict[date, float | None],
) -> list[float]:
    """Spread each day's forecast energy over its daylight hours. The list ends
    at the first hour of a day without a forecast."""
    shapes: list[float] = []
    for start in starts:
        sunrise, sunset = _daylight(hass, start.date())
        middle = start + timedelta(minutes=30)
        shapes.append(pv_clear_sky_w(middle, 1.0, sunrise, sunset))
    result: list[float] = []
    for index, start in enumerate(starts):
        energy = energy_by_day.get(start.date())
        if energy is None:
            break
        total = sum(
            shape
            for shape, other in zip(shapes, starts, strict=True)
            if other.date() == start.date()
        )
        result.append(energy * shapes[index] / total if total > 0 else 0.0)
    return result


class LoadHistory:
    """The consumption profile of one power sensor, from long term statistics."""

    def __init__(self, hass: HomeAssistant, entity_id: str | None) -> None:
        self._hass = hass
        self._entity_id = entity_id
        self._read_at: datetime | None = None
        self.profile: LoadProfile | None = None

    async def async_update(self, now: datetime) -> None:
        """Re-read the history now and then; without it there is no profile."""
        if self._entity_id is None or "recorder" not in self._hass.config.components:
            return
        if self._read_at is not None and now - self._read_at < HISTORY_MAX_AGE:
            return
        self._read_at = now
        try:
            rows = await get_instance(self._hass).async_add_executor_job(
                statistics_during_period,
                self._hass,
                now - timedelta(days=HISTORY_DAYS),
                None,
                {self._entity_id},
                "hour",
                {"power": "W"},
                {"mean"},
            )
        except Exception:  # the history is a bonus, never worth an outage
            _LOGGER.warning("Could not read the consumption history", exc_info=True)
            return
        samples: list[tuple[datetime, float]] = []
        for row in rows.get(self._entity_id, []):
            mean = row.get("mean")
            if mean is None:
                continue
            start = dt_util.utc_from_timestamp(row["start"])
            samples.append((dt_util.as_local(start), float(mean)))
        self.profile = build_profile(samples)


def expected_load(
    starts: list[datetime],
    profile: LoadProfile | None,
    current_w: float,
) -> tuple[list[float], str]:
    """Consumption of each hour from the history; the current power where the
    history says nothing."""
    values: list[float] = []
    known = 0
    for start in starts:
        value = profile.power_w(start) if profile is not None else None
        known += value is not None
        values.append(current_w if value is None else value)
    return values, "history" if known == len(starts) and known else "current"


def make_plan(
    hours: list[HourInput],
    *,
    preferences: Preferences,
    battery: BatterySpec | None,
    grid: GridLimits,
    soc_pct: float | None,
    wear_per_kwh: float,
    load_source: str,
) -> PlanningData:
    """The plan, the comparison and the device windows of ``hours``."""
    know_load = load_source != "current"
    comparison: dict[Strategy, DayPlan] = {}
    plan = best = None
    if battery is not None and soc_pct is not None:
        comparison = compare_strategies(
            hours,
            preferences=preferences,
            battery=battery,
            grid=grid,
            soc_pct=soc_pct,
            wear_per_kwh=wear_per_kwh,
            know_load=know_load,
        )
        plan = comparison[preferences.strategy]
        best = best_strategy(comparison, preferences.strategy)
    windows = {}
    for device in DEVICES:
        window = best_window(hours, device)
        if window is not None:
            windows[device.key] = window
    return PlanningData(
        hours=tuple(hours),
        plan=plan,
        comparison=comparison,
        best=best,
        without_battery=cost_without_battery(hours),
        windows=windows,
        start_soc=soc_pct,
        load_source=load_source,
        dear_deficit_wh=(
            dear_deficit_wh(hours, preferences.expensive_price) if know_load else None
        ),
    )

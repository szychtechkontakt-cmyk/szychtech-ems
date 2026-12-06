"""Energy totals integrated from power readings.

Home Assistant's Energy panel needs sensors that count energy (kWh) and only
go up. A real installation usually already has them, but when it only has
power sensors, the EMS can integrate their readings itself. Each interval is
counted with the average of the power at its ends (trapezoid rule), and an
interval longer than ``max_gap`` is not counted at all: a sensor that went
silent must not be turned into energy by guessing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Final

from .models import EnergySnapshot, Quantity

DEFAULT_MAX_GAP: Final = timedelta(minutes=10)

# Energy totals, by the key of their sensor.
PV: Final = "pv_energy"
LOAD: Final = "load_energy"
EV: Final = "ev_energy"
GRID_IMPORT: Final = "grid_import_energy"
GRID_EXPORT: Final = "grid_export_energy"
BATTERY_CHARGE: Final = "battery_charge_energy"
BATTERY_DISCHARGE: Final = "battery_discharge_energy"
ENERGY_KEYS: Final = (
    PV,
    LOAD,
    EV,
    GRID_IMPORT,
    GRID_EXPORT,
    BATTERY_CHARGE,
    BATTERY_DISCHARGE,
)


class EnergyAccumulator:
    """Integrates named powers (W) into totals (Wh)."""

    def __init__(self, max_gap: timedelta = DEFAULT_MAX_GAP) -> None:
        if max_gap <= timedelta(0):
            raise ValueError("max_gap must be positive")
        self.max_gap = max_gap
        self._totals: dict[str, float] = {}
        self._last_time: datetime | None = None
        self._last: dict[str, float] = {}

    @property
    def totals(self) -> Mapping[str, float]:
        """Watt-hours counted so far, by key."""
        return dict(self._totals)

    def restore(self, key: str, watt_hours: float) -> None:
        """Continue from a saved total (never lowers what is already counted)."""
        if math.isfinite(watt_hours) and watt_hours >= 0:
            self._totals[key] = max(self._totals.get(key, 0.0), watt_hours)

    def add(self, when: datetime, powers: Mapping[str, float]) -> None:
        """Count the interval since the previous call and remember ``powers``.

        Keys missing from ``powers`` (a sensor that was not readable) start a
        new interval when they return instead of being interpolated.
        """
        if self._last_time is not None:
            step = when - self._last_time
            if timedelta(0) < step <= self.max_gap:
                hours = step.total_seconds() / 3600.0
                for key, power in powers.items():
                    before = self._last.get(key)
                    if before is not None:
                        counted = (before + power) / 2.0 * hours
                        self._totals[key] = self._totals.get(key, 0.0) + counted
        self._last_time = when
        self._last = {k: p for k, p in powers.items() if math.isfinite(p) and p >= 0}


def powers_from_snapshot(
    snapshot: EnergySnapshot, max_age: timedelta
) -> dict[str, float]:
    """The powers of a snapshot as energy keys; stale or missing readings are
    left out."""

    def fresh(quantity: Quantity) -> float | None:
        return snapshot.fresh_value(quantity, max_age)

    powers: dict[str, float] = {}
    if (pv := fresh(Quantity.PV_POWER)) is not None:
        powers[PV] = max(pv, 0.0)
    if (load := fresh(Quantity.LOAD_POWER)) is not None:
        powers[LOAD] = max(load, 0.0)
    if (ev := fresh(Quantity.EV_POWER)) is not None:
        powers[EV] = max(ev, 0.0)
    if (grid := fresh(Quantity.GRID_POWER)) is not None:
        powers[GRID_IMPORT] = max(grid, 0.0)
        powers[GRID_EXPORT] = max(-grid, 0.0)
    if (battery := fresh(Quantity.BATTERY_POWER)) is not None:
        powers[BATTERY_CHARGE] = max(battery, 0.0)
        powers[BATTERY_DISCHARGE] = max(-battery, 0.0)
    return powers

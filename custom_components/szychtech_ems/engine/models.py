"""Shared data model of the engine.

``EnergySnapshot`` is the single input format for the simulator, the
strategies, the optimiser and the safety validator, whatever the data source
(simulator or Home Assistant entities).

Sign conventions (all powers in W):

* ``GRID_POWER``: positive = import from the grid, negative = export.
* ``BATTERY_POWER``: positive = charging, negative = discharging.
* ``PV_POWER``, ``LOAD_POWER``, ``EV_POWER``: never negative.

With these conventions the instantaneous balance, ignoring losses, is::

    pv + grid == load + ev + battery
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from .units import UnitError, ensure_finite

# Readings may be timestamped slightly after the snapshot because of clock
# differences between devices; anything later is treated as invalid data.
MAX_CLOCK_SKEW: Final = timedelta(seconds=60)


class InvalidDataError(ValueError):
    """Input data violates the engine's data model."""


class Quantity(StrEnum):
    """Quantities an ``EnergySnapshot`` can hold, in internal units."""

    PV_POWER = "pv_power"  # W, >= 0
    LOAD_POWER = "load_power"  # W, >= 0
    GRID_POWER = "grid_power"  # W, + import / - export
    BATTERY_POWER = "battery_power"  # W, + charging / - discharging
    BATTERY_SOC = "battery_soc"  # %, 0-100
    EV_POWER = "ev_power"  # W, >= 0
    IMPORT_PRICE = "import_price"  # currency/kWh
    EXPORT_PRICE = "export_price"  # currency/kWh


NON_NEGATIVE: Final = frozenset(
    {Quantity.PV_POWER, Quantity.LOAD_POWER, Quantity.EV_POWER}
)


def _finite(value: float, what: str) -> float:
    """``ensure_finite`` raising the model's own error type."""
    try:
        return ensure_finite(value, what)
    except UnitError as err:
        raise InvalidDataError(str(err)) from None


def _require_aware(value: datetime, what: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise InvalidDataError(f"{what} must be timezone-aware, got {value!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Reading:
    """One measured (or simulated) value with its origin and timestamp."""

    value: float
    measured_at: datetime
    source: str
    simulated: bool = False

    def __post_init__(self) -> None:
        value = _finite(self.value, f"reading from {self.source}")
        object.__setattr__(self, "value", value)
        _require_aware(self.measured_at, "measured_at")
        if not self.source:
            raise InvalidDataError("reading source must not be empty")


def _validate_range(quantity: Quantity, value: float) -> None:
    if quantity in NON_NEGATIVE and value < 0:
        raise InvalidDataError(f"{quantity} must not be negative, got {value}")
    if quantity is Quantity.BATTERY_SOC and not 0.0 <= value <= 100.0:
        raise InvalidDataError(f"{quantity} must be within 0-100 %, got {value}")


@dataclass(frozen=True, slots=True, kw_only=True)
class EnergySnapshot:
    """State of the installation at ``taken_at``.

    Missing quantities are simply absent. Use ``fresh_value`` to read a value
    only if it is recent enough to act on.
    """

    taken_at: datetime
    readings: Mapping[Quantity, Reading] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_aware(self.taken_at, "taken_at")
        for quantity, reading in self.readings.items():
            if not isinstance(quantity, Quantity):
                raise InvalidDataError(f"unknown quantity {quantity!r}")
            _validate_range(quantity, reading.value)
            if reading.measured_at > self.taken_at + MAX_CLOCK_SKEW:
                raise InvalidDataError(
                    f"{quantity} measured in the future: "
                    f"{reading.measured_at} > {self.taken_at}"
                )
        # Read-only copy: the snapshot must not change after creation.
        object.__setattr__(self, "readings", MappingProxyType(dict(self.readings)))

    def get(self, quantity: Quantity) -> Reading | None:
        """Return the reading of ``quantity`` or None if missing."""
        return self.readings.get(quantity)

    def age(self, quantity: Quantity) -> timedelta | None:
        """Return how old the reading is (never negative), None if missing."""
        reading = self.readings.get(quantity)
        if reading is None:
            return None
        return max(self.taken_at - reading.measured_at, timedelta(0))

    def is_fresh(self, quantity: Quantity, max_age: timedelta) -> bool:
        """True if ``quantity`` is present and not older than ``max_age``."""
        age = self.age(quantity)
        return age is not None and age <= max_age

    def fresh_value(self, quantity: Quantity, max_age: timedelta) -> float | None:
        """Return the value only if present and fresh, otherwise None."""
        if not self.is_fresh(quantity, max_age):
            return None
        return self.readings[quantity].value

    def missing(self, required: Iterable[Quantity]) -> frozenset[Quantity]:
        """Return the required quantities that have no reading."""
        return frozenset(q for q in required if q not in self.readings)

    def stale(self, max_age: timedelta) -> frozenset[Quantity]:
        """Return the quantities whose readings are older than ``max_age``."""
        return frozenset(q for q in self.readings if not self.is_fresh(q, max_age))

    @property
    def has_simulated_data(self) -> bool:
        """True if any reading comes from a simulation."""
        return any(r.simulated for r in self.readings.values())


@dataclass(frozen=True, slots=True, kw_only=True)
class BatterySpec:
    """Static parameters of a battery, in internal units."""

    capacity_wh: float
    max_charge_w: float
    max_discharge_w: float
    charge_efficiency: float = 0.95
    discharge_efficiency: float = 0.95
    min_soc_pct: float = 10.0
    max_soc_pct: float = 100.0

    def __post_init__(self) -> None:
        for name in ("capacity_wh", "max_charge_w", "max_discharge_w"):
            if _finite(getattr(self, name), name) <= 0:
                raise InvalidDataError(f"{name} must be positive")
        for name in ("charge_efficiency", "discharge_efficiency"):
            if not 0.0 < _finite(getattr(self, name), name) <= 1.0:
                raise InvalidDataError(f"{name} must be within (0, 1]")
        if not (
            0.0
            <= _finite(self.min_soc_pct, "min_soc_pct")
            < _finite(self.max_soc_pct, "max_soc_pct")
            <= 100.0
        ):
            raise InvalidDataError("required: 0 <= min_soc_pct < max_soc_pct <= 100")

    def stored_wh(self, soc_pct: float) -> float:
        """Energy stored at ``soc_pct``."""
        return self.capacity_wh * soc_pct / 100.0

    def soc_pct(self, stored_wh: float) -> float:
        """State of charge for ``stored_wh`` of stored energy."""
        return stored_wh / self.capacity_wh * 100.0

    def usable_wh(self, soc_pct: float) -> float:
        """Stored energy above the minimum SOC (before discharge losses)."""
        return max(self.stored_wh(soc_pct) - self.stored_wh(self.min_soc_pct), 0.0)

    def headroom_wh(self, soc_pct: float) -> float:
        """Energy that can still be stored before reaching the maximum SOC."""
        return max(self.stored_wh(self.max_soc_pct) - self.stored_wh(soc_pct), 0.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class GridLimits:
    """Grid connection limits in W; None means no limit configured."""

    max_import_w: float | None = None
    max_export_w: float | None = None

    def __post_init__(self) -> None:
        if self.max_import_w is not None and (
            _finite(self.max_import_w, "max_import_w") <= 0
        ):
            raise InvalidDataError("max_import_w must be positive")
        if self.max_export_w is not None and (
            _finite(self.max_export_w, "max_export_w") < 0
        ):
            raise InvalidDataError("max_export_w must not be negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class InverterSpec:
    """Limits of a hybrid inverter, independent of the battery's own limits.

    ``max_ac_power_w`` bounds the AC side in both directions (PV plus battery
    discharge feeding the house and grid, or grid charging the battery);
    ``max_battery_power_w`` bounds the inverter's battery port, which can be
    lower than what the battery itself accepts.
    """

    max_ac_power_w: float
    max_battery_power_w: float | None = None

    def __post_init__(self) -> None:
        if _finite(self.max_ac_power_w, "max_ac_power_w") <= 0:
            raise InvalidDataError("max_ac_power_w must be positive")
        if self.max_battery_power_w is not None and (
            _finite(self.max_battery_power_w, "max_battery_power_w") <= 0
        ):
            raise InvalidDataError("max_battery_power_w must be positive")


@dataclass(frozen=True, slots=True, kw_only=True)
class Tariff:
    """Energy prices per kWh in one currency. Negative prices are allowed."""

    import_per_kwh: float
    export_per_kwh: float
    currency: str

    def __post_init__(self) -> None:
        _finite(self.import_per_kwh, "import_per_kwh")
        _finite(self.export_per_kwh, "export_per_kwh")
        if not self.currency.strip():
            raise InvalidDataError("currency must not be empty")

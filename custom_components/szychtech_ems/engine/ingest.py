"""Turn raw sensor states into validated readings and an EnergySnapshot.

Raw states come from any source (Home Assistant entities today, Modbus or
MQTT adapters later) as text plus unit and timestamp. Nothing here trusts the
input: every value is parsed, converted to internal units and checked. A
value that cannot be used is dropped and the reason is reported, so the
optimiser sees a missing quantity instead of a wrong one.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final

from .models import (
    MAX_CLOCK_SKEW,
    NON_NEGATIVE,
    EnergySnapshot,
    InvalidDataError,
    Quantity,
    Reading,
)
from .units import UnitError, to_percent, to_price_per_kwh, to_watts

UNAVAILABLE_STATES: Final = frozenset({"unknown", "unavailable", "none", ""})

# Inverters and meters often report a few watts below zero (standby,
# measurement noise). Such values are treated as 0; anything lower is wrong.
NOISE_TOLERANCE_W: Final = 50.0

POWER_QUANTITIES: Final = frozenset(
    {
        Quantity.PV_POWER,
        Quantity.LOAD_POWER,
        Quantity.GRID_POWER,
        Quantity.BATTERY_POWER,
        Quantity.EV_POWER,
    }
)
PRICE_QUANTITIES: Final = frozenset({Quantity.IMPORT_PRICE, Quantity.EXPORT_PRICE})
# Quantities whose sign convention differs between vendors.
INVERTIBLE: Final = frozenset({Quantity.GRID_POWER, Quantity.BATTERY_POWER})


class IngestIssue(StrEnum):
    """Why a configured source could not be used."""

    MISSING_SOURCE = "missing_source"  # entity does not exist
    UNAVAILABLE = "unavailable"  # unknown / unavailable
    NOT_NUMERIC = "not_numeric"
    BAD_UNIT = "bad_unit"
    OUT_OF_RANGE = "out_of_range"
    FUTURE_TIMESTAMP = "future_timestamp"


@dataclass(frozen=True, slots=True, kw_only=True)
class RawState:
    """A raw state as reported by a source."""

    source: str  # e.g. entity id
    state: str
    unit: str | None
    updated_at: datetime  # when the value was last reported


@dataclass(frozen=True, slots=True)
class IngestResult:
    reading: Reading | None
    issue: IngestIssue | None = None
    detail: str = ""


def _convert(quantity: Quantity, value: float, unit: str | None) -> float:
    if quantity in POWER_QUANTITIES:
        if unit is None:
            raise UnitError("power without a unit")
        return to_watts(value, unit)
    if quantity is Quantity.BATTERY_SOC:
        return to_percent(value, unit or "%")
    if quantity in PRICE_QUANTITIES:
        if unit is None:
            raise UnitError("price without a unit")
        price, _currency = to_price_per_kwh(value, unit)
        return price
    raise UnitError(f"unsupported quantity {quantity}")


def ingest(
    quantity: Quantity, raw: RawState | None, *, invert: bool = False
) -> IngestResult:
    """Validate one raw state and convert it to a reading."""
    if raw is None:
        return IngestResult(None, IngestIssue.MISSING_SOURCE)
    if raw.state.strip().lower() in UNAVAILABLE_STATES:
        return IngestResult(None, IngestIssue.UNAVAILABLE, raw.state)
    try:
        value = float(raw.state)
    except ValueError:
        return IngestResult(None, IngestIssue.NOT_NUMERIC, raw.state)
    if not math.isfinite(value):
        return IngestResult(None, IngestIssue.NOT_NUMERIC, raw.state)

    try:
        value = _convert(quantity, value, raw.unit)
    except UnitError as err:
        issue = (
            IngestIssue.OUT_OF_RANGE
            if quantity is Quantity.BATTERY_SOC and raw.unit in (None, "%")
            else IngestIssue.BAD_UNIT
        )
        return IngestResult(None, issue, str(err))

    if invert and quantity in INVERTIBLE:
        value = -value
    if quantity in NON_NEGATIVE and value < 0:
        if value < -NOISE_TOLERANCE_W:
            return IngestResult(None, IngestIssue.OUT_OF_RANGE, f"{value} W")
        value = 0.0

    try:
        reading = Reading(value=value, measured_at=raw.updated_at, source=raw.source)
    except InvalidDataError as err:
        return IngestResult(None, IngestIssue.OUT_OF_RANGE, str(err))
    return IngestResult(reading)


def build_snapshot(
    now: datetime,
    sources: Mapping[Quantity, RawState | None],
    *,
    inverted: frozenset[Quantity] = frozenset(),
) -> tuple[EnergySnapshot, dict[Quantity, IngestResult]]:
    """Build a snapshot from all configured sources.

    Returns the snapshot (only usable readings) and the per-quantity results,
    so callers can report which sources have problems.
    """
    results: dict[Quantity, IngestResult] = {}
    readings: dict[Quantity, Reading] = {}
    for quantity, raw in sources.items():
        result = ingest(quantity, raw, invert=quantity in inverted)
        # Small clock skews are harmless; a reading far in the future is not.
        if (
            result.reading is not None
            and result.reading.measured_at - now > MAX_CLOCK_SKEW
        ):
            skew = result.reading.measured_at - now
            result = IngestResult(None, IngestIssue.FUTURE_TIMESTAMP, str(skew))
        if result.reading is not None:
            readings[quantity] = result.reading
        results[quantity] = result
    return EnergySnapshot(taken_at=now, readings=readings), results

"""Tests for engine.models (EnergySnapshot and static parameters)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    InvalidDataError,
    Quantity,
    Reading,
    Tariff,
)

NOW = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
NAIVE = datetime(2026, 6, 21, 12, 0)  # noqa: DTZ001 - deliberately naive
FIVE_MIN = timedelta(minutes=5)


def reading(value: float, age: timedelta = timedelta(0), **kwargs: Any) -> Reading:
    return Reading(
        value=value,
        measured_at=NOW - age,
        source=kwargs.pop("source", "sensor.test"),
        **kwargs,
    )


def sunny_noon() -> EnergySnapshot:
    """The example from the design discussion: 4.2 kW PV, export 2.9 kW."""
    return EnergySnapshot(
        taken_at=NOW,
        readings={
            Quantity.PV_POWER: reading(4200),
            Quantity.LOAD_POWER: reading(1300),
            Quantity.GRID_POWER: reading(-2900),
            Quantity.BATTERY_POWER: reading(0),
            Quantity.BATTERY_SOC: reading(65, age=timedelta(minutes=10)),
            Quantity.EV_POWER: reading(0),
        },
    )


# --- Reading -----------------------------------------------------------------


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_reading_rejects_non_finite(value: float) -> None:
    with pytest.raises(InvalidDataError):
        reading(value)


def test_reading_requires_timezone() -> None:
    with pytest.raises(InvalidDataError):
        Reading(value=1, measured_at=NAIVE, source="x")


def test_reading_requires_source() -> None:
    with pytest.raises(InvalidDataError):
        reading(1, source="")


def test_reading_is_immutable() -> None:
    r = reading(1)
    with pytest.raises(AttributeError):
        r.value = 2  # type: ignore[misc]


# --- EnergySnapshot ------------------------------------------------------------


def fresh(snapshot: EnergySnapshot, quantity: Quantity) -> float:
    value = snapshot.fresh_value(quantity, FIVE_MIN)
    assert value is not None, quantity
    return value


def test_balance_of_the_example_holds() -> None:
    s = sunny_noon()
    supply = fresh(s, Quantity.PV_POWER) + fresh(s, Quantity.GRID_POWER)
    demand = (
        fresh(s, Quantity.LOAD_POWER)
        + fresh(s, Quantity.EV_POWER)
        + fresh(s, Quantity.BATTERY_POWER)
    )
    assert supply == demand


def test_missing_quantities() -> None:
    s = sunny_noon()
    assert s.get(Quantity.IMPORT_PRICE) is None
    assert s.age(Quantity.IMPORT_PRICE) is None
    assert s.missing([Quantity.PV_POWER, Quantity.IMPORT_PRICE]) == {
        Quantity.IMPORT_PRICE
    }


def test_stale_reading_is_not_used() -> None:
    """Safety: a 10 minute old SOC must not be acted on with a 5 minute limit."""
    s = sunny_noon()
    assert s.age(Quantity.BATTERY_SOC) == timedelta(minutes=10)
    assert s.fresh_value(Quantity.BATTERY_SOC, FIVE_MIN) is None
    assert s.fresh_value(Quantity.BATTERY_SOC, timedelta(minutes=15)) == 65
    assert s.stale(FIVE_MIN) == {Quantity.BATTERY_SOC}


def test_small_clock_skew_is_tolerated() -> None:
    s = EnergySnapshot(
        taken_at=NOW,
        readings={Quantity.PV_POWER: reading(100, age=timedelta(seconds=-30))},
    )
    assert s.age(Quantity.PV_POWER) == timedelta(0)


def test_reading_from_the_future_is_rejected() -> None:
    with pytest.raises(InvalidDataError):
        EnergySnapshot(
            taken_at=NOW,
            readings={Quantity.PV_POWER: reading(100, age=timedelta(minutes=-5))},
        )


@pytest.mark.parametrize(
    ("quantity", "value"),
    [
        (Quantity.PV_POWER, -1),
        (Quantity.LOAD_POWER, -0.5),
        (Quantity.EV_POWER, -100),
        (Quantity.BATTERY_SOC, 101),
        (Quantity.BATTERY_SOC, -1),
    ],
)
def test_physically_impossible_values_are_rejected(
    quantity: Quantity, value: float
) -> None:
    with pytest.raises(InvalidDataError):
        EnergySnapshot(taken_at=NOW, readings={quantity: reading(value)})


@pytest.mark.parametrize(
    ("quantity", "value"),
    [
        (Quantity.GRID_POWER, -5000),
        (Quantity.BATTERY_POWER, -3000),
        (Quantity.IMPORT_PRICE, -0.1),
    ],
)
def test_signed_quantities_accept_negative_values(
    quantity: Quantity, value: float
) -> None:
    s = EnergySnapshot(taken_at=NOW, readings={quantity: reading(value)})
    assert s.fresh_value(quantity, FIVE_MIN) == value


def test_snapshot_requires_timezone() -> None:
    with pytest.raises(InvalidDataError):
        EnergySnapshot(taken_at=NAIVE)


def test_snapshot_rejects_unknown_quantity_keys() -> None:
    with pytest.raises(InvalidDataError):
        EnergySnapshot(taken_at=NOW, readings={"pv": reading(1)})  # type: ignore[dict-item]


def test_snapshot_is_read_only_even_if_source_dict_changes() -> None:
    source = {Quantity.PV_POWER: reading(100)}
    s = EnergySnapshot(taken_at=NOW, readings=source)
    source[Quantity.PV_POWER] = reading(999)
    assert s.fresh_value(Quantity.PV_POWER, FIVE_MIN) == 100
    with pytest.raises(TypeError):
        s.readings[Quantity.PV_POWER] = reading(1)  # type: ignore[index]


def test_simulated_flag() -> None:
    assert not sunny_noon().has_simulated_data
    s = EnergySnapshot(
        taken_at=NOW,
        readings={Quantity.PV_POWER: reading(100, simulated=True, source="sim")},
    )
    assert s.has_simulated_data


@given(age_s=st.integers(min_value=0, max_value=3600))
def test_freshness_boundary(age_s: int) -> None:
    s = EnergySnapshot(
        taken_at=NOW,
        readings={Quantity.PV_POWER: reading(1, age=timedelta(seconds=age_s))},
    )
    assert s.is_fresh(Quantity.PV_POWER, FIVE_MIN) == (age_s <= 300)


# --- BatterySpec ---------------------------------------------------------------


def battery(**overrides: Any) -> BatterySpec:
    params: dict[str, Any] = {
        "capacity_wh": 10000,
        "max_charge_w": 5000,
        "max_discharge_w": 5000,
        "min_soc_pct": 10,
        "max_soc_pct": 95,
    }
    params.update(overrides)
    return BatterySpec(**params)


def test_battery_energy_helpers() -> None:
    b = battery()
    assert b.stored_wh(65) == pytest.approx(6500)
    assert b.soc_pct(6500) == pytest.approx(65)
    assert b.usable_wh(65) == pytest.approx(5500)
    assert b.headroom_wh(65) == pytest.approx(3000)
    assert b.usable_wh(5) == 0
    assert b.headroom_wh(100) == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"capacity_wh": 0},
        {"max_charge_w": -1},
        {"max_discharge_w": math.nan},
        {"charge_efficiency": 0},
        {"discharge_efficiency": 1.01},
        {"min_soc_pct": 50, "max_soc_pct": 50},
        {"min_soc_pct": -1},
        {"max_soc_pct": 101},
    ],
)
def test_invalid_battery_spec_is_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(InvalidDataError):
        battery(**overrides)


@given(soc=st.floats(min_value=0, max_value=100, allow_nan=False))
def test_usable_plus_reserve_plus_headroom_is_capacity(soc: float) -> None:
    b = battery()
    reserve = b.stored_wh(b.min_soc_pct)
    stored = b.stored_wh(soc)
    if b.min_soc_pct <= soc <= b.max_soc_pct:
        total = b.usable_wh(soc) + reserve + b.headroom_wh(soc)
        assert total == pytest.approx(b.stored_wh(b.max_soc_pct))
    assert b.usable_wh(soc) <= max(stored, 0)


# --- GridLimits and Tariff -----------------------------------------------------


def test_grid_limits() -> None:
    assert GridLimits().max_import_w is None
    assert GridLimits(max_import_w=11000, max_export_w=0).max_export_w == 0
    with pytest.raises(InvalidDataError):
        GridLimits(max_import_w=0)
    with pytest.raises(InvalidDataError):
        GridLimits(max_export_w=-1)


def test_tariff() -> None:
    t = Tariff(import_per_kwh=0.95, export_per_kwh=-0.05, currency="PLN")
    assert t.export_per_kwh < 0
    with pytest.raises(InvalidDataError):
        Tariff(import_per_kwh=math.inf, export_per_kwh=0, currency="PLN")
    with pytest.raises(InvalidDataError):
        Tariff(import_per_kwh=1, export_per_kwh=0, currency=" ")

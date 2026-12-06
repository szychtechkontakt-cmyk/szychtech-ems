"""Tests for engine.energy (integration of power into energy) and engine.forecast."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.energy import (
    BATTERY_CHARGE,
    BATTERY_DISCHARGE,
    GRID_EXPORT,
    GRID_IMPORT,
    PV,
    EnergyAccumulator,
    powers_from_snapshot,
)
from engine.forecast import PvForecast, parse_energy_wh, simulated_pv_forecast
from engine.models import EnergySnapshot, Quantity, Reading

T0 = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)


# --- energy ---------------------------------------------------------------------------


def test_constant_power_integrates_to_energy() -> None:
    acc = EnergyAccumulator()
    for step in range(7):  # one hour in 10 minute steps
        acc.add(T0 + minutes(10 * step), {PV: 3000.0})
    assert acc.totals[PV] == pytest.approx(3000.0)  # 3 kW for 1 h = 3 kWh


def test_the_trapezoid_rule_uses_the_average_of_both_ends() -> None:
    acc = EnergyAccumulator()
    acc.add(T0, {PV: 0.0})
    acc.add(T0 + minutes(6), {PV: 1000.0})
    assert acc.totals[PV] == pytest.approx(50.0)  # (0 + 1000) / 2 * 0.1 h


def test_a_long_gap_is_not_counted() -> None:
    acc = EnergyAccumulator(max_gap=minutes(10))
    acc.add(T0, {PV: 2000.0})
    acc.add(T0 + minutes(30), {PV: 2000.0})  # sensor was silent
    assert acc.totals.get(PV, 0.0) == 0.0
    acc.add(T0 + minutes(35), {PV: 2000.0})
    assert acc.totals[PV] == pytest.approx(2000.0 * 5 / 60)


def test_a_key_that_disappears_is_not_interpolated() -> None:
    acc = EnergyAccumulator()
    acc.add(T0, {PV: 1000.0, GRID_IMPORT: 500.0})
    acc.add(T0 + minutes(5), {PV: 1000.0})  # grid sensor unreadable
    acc.add(T0 + minutes(10), {PV: 1000.0, GRID_IMPORT: 500.0})
    assert acc.totals.get(GRID_IMPORT, 0.0) == 0.0
    assert acc.totals[PV] == pytest.approx(1000.0 * 10 / 60)


def test_a_clock_that_goes_back_counts_nothing() -> None:
    acc = EnergyAccumulator()
    acc.add(T0, {PV: 1000.0})
    acc.add(T0 - minutes(5), {PV: 1000.0})
    acc.add(T0 - minutes(5), {PV: 1000.0})
    assert acc.totals.get(PV, 0.0) == 0.0


def test_restore_continues_a_saved_total_and_never_lowers_it() -> None:
    acc = EnergyAccumulator()
    acc.restore(PV, 5000.0)
    acc.add(T0, {PV: 1000.0})
    acc.add(T0 + minutes(6), {PV: 1000.0})
    assert acc.totals[PV] == pytest.approx(5100.0)
    acc.restore(PV, 10.0)  # an older, smaller value
    assert acc.totals[PV] == pytest.approx(5100.0)
    acc.restore(PV, float("nan"))
    acc.restore(PV, -5.0)
    assert acc.totals[PV] == pytest.approx(5100.0)


def test_max_gap_must_be_positive() -> None:
    with pytest.raises(ValueError, match="max_gap"):
        EnergyAccumulator(max_gap=timedelta(0))


@given(
    st.lists(
        st.tuples(st.integers(1, 600), st.floats(0, 20000)), min_size=2, max_size=40
    )
)
def test_totals_never_decrease_and_never_exceed_the_peak(
    samples: list[tuple[int, float]],
) -> None:
    acc = EnergyAccumulator(max_gap=timedelta(hours=1))
    when = T0
    previous = 0.0
    peak = max(power for _step, power in samples)
    elapsed = 0.0
    for step, power in samples:
        when += timedelta(seconds=step)
        elapsed += step
        acc.add(when, {PV: power})
        current = acc.totals.get(PV, 0.0)
        assert current >= previous - 1e-9
        previous = current
    assert previous <= peak * elapsed / 3600.0 + 1e-6


def snapshot(**values: float) -> EnergySnapshot:
    names = {
        "pv": Quantity.PV_POWER,
        "grid": Quantity.GRID_POWER,
        "battery": Quantity.BATTERY_POWER,
    }
    readings = {
        names[key]: Reading(value=value, measured_at=T0, source="test")
        for key, value in values.items()
    }
    return EnergySnapshot(taken_at=T0, readings=readings)


def test_powers_are_split_into_the_energy_directions() -> None:
    powers = powers_from_snapshot(
        snapshot(pv=2000, grid=-700, battery=-1200), minutes(5)
    )
    assert powers[PV] == 2000
    assert powers[GRID_IMPORT] == 0
    assert powers[GRID_EXPORT] == 700
    assert powers[BATTERY_CHARGE] == 0
    assert powers[BATTERY_DISCHARGE] == 1200


def test_stale_and_missing_readings_are_left_out() -> None:
    old = EnergySnapshot(
        taken_at=T0 + minutes(30),
        readings={Quantity.PV_POWER: Reading(value=500, measured_at=T0, source="t")},
    )
    assert powers_from_snapshot(old, minutes(5)) == {}


# --- forecast -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "unit", "wh"),
    [
        ("12.5", "kWh", 12500.0),
        ("12500", "Wh", 12500.0),
        ("0.0125", "MWh", 12500.0),
        ("0", "kWh", 0.0),
    ],
)
def test_forecast_states_are_converted_to_watt_hours(
    state: str, unit: str, wh: float
) -> None:
    assert parse_energy_wh(state, unit) == pytest.approx(wh)


@pytest.mark.parametrize(
    ("state", "unit"),
    [
        ("unknown", "kWh"),
        ("unavailable", "kWh"),
        ("abc", "kWh"),
        ("-3", "kWh"),
        ("nan", "kWh"),
        ("inf", "kWh"),
        ("5", None),
        ("5", "parsecs"),
    ],
)
def test_unusable_forecast_states_are_refused(state: str, unit: str | None) -> None:
    assert parse_energy_wh(state, unit) is None


def test_ahead_adds_what_is_known() -> None:
    assert PvForecast(remaining_today_wh=2000, tomorrow_wh=9000).ahead_wh == 11000
    assert PvForecast(tomorrow_wh=9000).ahead_wh == 9000
    assert PvForecast().ahead_wh is None


def test_the_simulated_forecast_follows_the_clear_sky_model() -> None:
    noon = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
    morning = noon.replace(hour=6)
    at_noon = simulated_pv_forecast(noon, 6000.0, 6.0, 20.0)
    at_dawn = simulated_pv_forecast(morning, 6000.0, 6.0, 20.0)
    assert at_noon.source == "simulation"
    assert at_dawn.remaining_today_wh is not None
    assert at_noon.remaining_today_wh is not None
    assert at_dawn.remaining_today_wh > at_noon.remaining_today_wh > 0
    # Tomorrow is a whole day, the same whenever you ask.
    assert at_noon.tomorrow_wh == pytest.approx(at_dawn.tomorrow_wh or 0)
    assert at_noon.tomorrow_wh is not None
    assert at_noon.tomorrow_wh > at_dawn.remaining_today_wh * 0.99
    # A 6 kW array makes tens of kWh on a clear summer day.
    assert 20_000 < at_noon.tomorrow_wh < 90_000


def test_no_pv_array_means_no_forecast_energy() -> None:
    forecast = simulated_pv_forecast(T0, 0.0, 6.0, 20.0)
    assert forecast.remaining_today_wh == 0.0
    assert forecast.tomorrow_wh == 0.0

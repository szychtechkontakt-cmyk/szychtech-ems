"""Tests for the deterministic simulator (engine.simulator, engine.profiles)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.models import BatterySpec, GridLimits, Quantity, Tariff
from engine.profiles import ev_charging_w, household_load_w, pv_clear_sky_w
from engine.simulator import (
    SimulationConfig,
    SimulationStatus,
    Simulator,
    StepInputs,
    dispatch,
    next_soc_pct,
)

HOUR = timedelta(hours=1)
MIDNIGHT = datetime(2026, 6, 21, 0, 0, tzinfo=UTC)
TARIFF = Tariff(import_per_kwh=1.0, export_per_kwh=0.3, currency="PLN")


def battery(**overrides: Any) -> BatterySpec:
    params: dict[str, Any] = {
        "capacity_wh": 10000,
        "max_charge_w": 5000,
        "max_discharge_w": 5000,
        "charge_efficiency": 1.0,
        "discharge_efficiency": 1.0,
        "min_soc_pct": 10,
        "max_soc_pct": 90,
    }
    params.update(overrides)
    return BatterySpec(**params)


def run(
    inputs: StepInputs,
    *,
    soc: float = 50,
    bat: BatterySpec | None = None,
    grid: GridLimits | None = None,
    step: timedelta = HOUR,
) -> Any:
    return dispatch(
        inputs,
        battery=bat if bat is not None else battery(),
        soc_pct=soc,
        grid=grid or GridLimits(),
        step=step,
    )


# --- dispatch: basic behaviour -----------------------------------------------


def test_surplus_charges_battery() -> None:
    f = run(StepInputs(pv_w=4000, load_w=1000))
    assert f.battery_w == 3000
    assert f.grid_w == 0


def test_deficit_discharges_battery() -> None:
    f = run(StepInputs(pv_w=0, load_w=1500, ev_w=500))
    assert f.battery_w == -2000
    assert f.grid_w == 0


def test_charge_power_limit_exports_the_rest() -> None:
    f = run(StepInputs(pv_w=9000, load_w=1000), soc=20)
    assert f.battery_w == 5000
    assert f.grid_w == -3000
    assert f.grid_export_w == 3000


def test_discharge_power_limit_imports_the_rest() -> None:
    f = run(StepInputs(pv_w=0, load_w=7000), soc=80)
    assert f.battery_w == -5000
    assert f.grid_import_w == 2000


def test_full_battery_does_not_charge() -> None:
    f = run(StepInputs(pv_w=4000, load_w=1000), soc=90)
    assert f.battery_w == 0
    assert f.grid_w == -3000


def test_battery_at_minimum_soc_does_not_discharge() -> None:
    f = run(StepInputs(pv_w=0, load_w=1000), soc=10)
    assert f.battery_w == 0
    assert f.grid_w == 1000


def test_charging_is_limited_by_remaining_room() -> None:
    """At 85 % only 500 Wh fit below 90 %: one hour allows only 500 W."""
    f = run(StepInputs(pv_w=4000, load_w=0), soc=85)
    assert f.battery_w == pytest.approx(500)


def test_discharging_is_limited_by_energy_above_minimum() -> None:
    f = run(StepInputs(pv_w=0, load_w=4000), soc=15)
    assert f.battery_w == pytest.approx(-500)


def test_shorter_step_allows_full_power_near_the_limit() -> None:
    """500 Wh of room over 6 minutes allows the full 5 kW."""
    f = run(StepInputs(pv_w=6000, load_w=0), soc=85, step=timedelta(minutes=6))
    assert f.battery_w == pytest.approx(5000)


def test_without_battery_grid_takes_everything() -> None:
    f = dispatch(
        StepInputs(pv_w=1000, load_w=3000),
        battery=None,
        soc_pct=0,
        grid=GridLimits(),
        step=HOUR,
    )
    assert f.battery_w == 0
    assert f.grid_w == 2000
    assert f.losses_w == 0


def test_setpoint_overrides_self_consumption_within_limits() -> None:
    f = run(StepInputs(pv_w=0, load_w=1000, battery_setpoint_w=8000), soc=20)
    assert f.battery_w == 5000  # clamped to max charge power
    assert f.grid_w == 6000


# --- dispatch: efficiency and SOC --------------------------------------------


def test_losses_and_soc_with_efficiency() -> None:
    b = battery(charge_efficiency=0.9, discharge_efficiency=0.9)
    charge = run(StepInputs(pv_w=1000, load_w=0), bat=b)
    assert charge.battery_w == 1000
    assert charge.losses_w == pytest.approx(100)
    assert next_soc_pct(b, 50, 1000, HOUR) == pytest.approx(59)  # +900 Wh

    discharge = run(StepInputs(pv_w=0, load_w=900), bat=b)
    assert discharge.battery_w == -900
    assert discharge.losses_w == pytest.approx(100)
    assert next_soc_pct(b, 50, -900, HOUR) == pytest.approx(40)  # -1000 Wh


# --- dispatch: grid limits ------------------------------------------------------


def test_import_limit_slows_ev_charging_first() -> None:
    f = run(
        StepInputs(pv_w=0, load_w=4000, ev_w=11000),
        soc=10,
        grid=GridLimits(max_import_w=11000),
    )
    assert f.grid_w == 11000
    assert f.ev_w == 7000
    assert f.ev_curtailed_w == 4000
    assert not f.grid_limit_exceeded


def test_import_limit_stops_forced_grid_charging_before_ev() -> None:
    f = run(
        StepInputs(pv_w=0, load_w=2000, ev_w=3000, battery_setpoint_w=5000),
        grid=GridLimits(max_import_w=8000),
    )
    assert f.battery_w == 3000
    assert f.ev_w == 3000
    assert f.grid_w == 8000


def test_import_limit_exceeded_by_house_load_is_flagged() -> None:
    f = run(
        StepInputs(pv_w=0, load_w=12000), soc=10, grid=GridLimits(max_import_w=11000)
    )
    assert f.grid_limit_exceeded
    assert f.grid_w == 12000  # the house load itself cannot be curtailed


def test_export_limit_curtails_pv() -> None:
    f = run(
        StepInputs(pv_w=10000, load_w=1000), soc=90, grid=GridLimits(max_export_w=4000)
    )
    assert f.grid_w == -4000
    assert f.pv_w == 5000
    assert f.pv_curtailed_w == 5000


def test_export_limit_reduces_forced_discharge_before_curtailing_pv() -> None:
    """Regression (found by hypothesis): forced discharge must not export."""
    f = run(
        StepInputs(pv_w=2000, load_w=1000, battery_setpoint_w=-3000),
        grid=GridLimits(max_export_w=0),
    )
    assert f.grid_w == 0
    assert f.pv_w == 2000  # PV is not wasted: the surplus goes to the battery
    assert f.battery_w == 1000
    assert f.pv_curtailed_w == 0


def test_zero_export_limit() -> None:
    f = run(StepInputs(pv_w=3000, load_w=1000), soc=90, grid=GridLimits(max_export_w=0))
    assert f.grid_w == 0
    assert f.pv_w == 1000


# --- dispatch: invariants for any input ------------------------------------------

power = st.floats(min_value=0, max_value=30000, allow_nan=False)


@settings(max_examples=400)
@given(
    pv=power,
    load=power,
    ev=power,
    soc=st.floats(min_value=0, max_value=100, allow_nan=False),
    setpoint=st.none() | st.floats(min_value=-20000, max_value=20000, allow_nan=False),
    max_import=st.none() | st.floats(min_value=1, max_value=40000, allow_nan=False),
    max_export=st.none() | st.floats(min_value=0, max_value=40000, allow_nan=False),
    minutes=st.integers(min_value=1, max_value=60),
    eff=st.floats(min_value=0.5, max_value=1.0, allow_nan=False),
)
def test_dispatch_invariants(
    pv: float,
    load: float,
    ev: float,
    soc: float,
    setpoint: float | None,
    max_import: float | None,
    max_export: float | None,
    minutes: int,
    eff: float,
) -> None:
    b = battery(charge_efficiency=eff, discharge_efficiency=eff)
    step = timedelta(minutes=minutes)
    f = dispatch(
        StepInputs(pv_w=pv, load_w=load, ev_w=ev, battery_setpoint_w=setpoint),
        battery=b,
        soc_pct=soc,
        grid=GridLimits(max_import_w=max_import, max_export_w=max_export),
        step=step,
    )
    # Power balance holds exactly (no energy appears or disappears).
    assert f.pv_w + f.grid_w == pytest.approx(f.load_w + f.ev_w + f.battery_w, abs=1e-6)
    # Curtailment only reduces, never increases.
    assert 0 <= f.pv_w <= pv + 1e-9
    assert 0 <= f.ev_w <= ev + 1e-9
    # Battery power limits.
    assert -b.max_discharge_w - 1e-9 <= f.battery_w <= b.max_charge_w + 1e-9
    # Never charge and discharge at the same time.
    assert f.battery_charge_w == 0 or f.battery_discharge_w == 0
    # Export limit is always respected (PV can always be curtailed).
    if max_export is not None:
        assert f.grid_export_w <= max_export + 1e-6
    # SOC never leaves the allowed window when it starts inside it.
    new_soc = next_soc_pct(b, soc, f.battery_w, step)
    if b.min_soc_pct <= soc <= b.max_soc_pct:
        assert b.min_soc_pct - 1e-6 <= new_soc <= b.max_soc_pct + 1e-6
    assert f.losses_w >= 0


# --- profiles ------------------------------------------------------------------


def test_pv_profile() -> None:
    assert pv_clear_sky_w(MIDNIGHT, 6000) == 0
    assert pv_clear_sky_w(MIDNIGHT.replace(hour=13), 6000) == pytest.approx(6000)
    assert 0 < pv_clear_sky_w(MIDNIGHT.replace(hour=8), 6000) < 6000
    assert pv_clear_sky_w(MIDNIGHT.replace(hour=21), 6000) == 0


def test_load_profile_has_evening_peak() -> None:
    night = household_load_w(MIDNIGHT.replace(hour=3), 500)
    evening = household_load_w(MIDNIGHT.replace(hour=19), 500)
    assert night == pytest.approx(500, rel=0.01)
    assert evening > 2 * night


def test_ev_window_including_wrap_around_midnight() -> None:
    assert ev_charging_w(MIDNIGHT.replace(hour=19), 7400) == 7400
    assert ev_charging_w(MIDNIGHT.replace(hour=23), 7400) == 0
    assert ev_charging_w(MIDNIGHT.replace(hour=23), 7400, 22, 6) == 7400
    assert ev_charging_w(MIDNIGHT.replace(hour=3), 7400, 22, 6) == 7400
    assert ev_charging_w(MIDNIGHT.replace(hour=12), 7400, 22, 6) == 0


# --- Simulator --------------------------------------------------------------------


def config(**overrides: Any) -> SimulationConfig:
    params: dict[str, Any] = {
        "pv_peak_w": 6000,
        "base_load_w": 500,
        "tariff": TARIFF,
        "battery": battery(charge_efficiency=0.95, discharge_efficiency=0.95),
        "initial_soc_pct": 50,
        "grid": GridLimits(max_import_w=11000),
        "ev_charger_w": 7400,
    }
    params.update(overrides)
    return SimulationConfig(**params)


def test_simulator_is_deterministic() -> None:
    a, b = Simulator(config(), MIDNIGHT), Simulator(config(), MIDNIGHT)
    a.advance(MIDNIGHT + timedelta(hours=30))
    b.advance(MIDNIGHT + timedelta(hours=30))
    assert a.totals == b.totals
    assert a.soc_pct == b.soc_pct


def test_one_long_advance_equals_many_short_ones() -> None:
    one, many = Simulator(config(), MIDNIGHT), Simulator(config(), MIDNIGHT)
    one.advance(MIDNIGHT + 3 * HOUR)
    for minute in range(1, 181):
        many.advance(MIDNIGHT + timedelta(minutes=minute))
    assert one.totals == many.totals
    assert one.soc_pct == many.soc_pct


def test_energy_is_conserved_over_a_day() -> None:
    sim = Simulator(config(), MIDNIGHT)
    sim.advance(MIDNIGHT + timedelta(days=1))
    t = sim.totals
    supply = t.pv_wh + t.grid_import_wh + t.battery_discharge_wh
    demand = t.load_wh + t.ev_wh + t.grid_export_wh + t.battery_charge_wh
    assert supply == pytest.approx(demand, rel=1e-9)

    b = sim.config.battery
    assert b is not None
    stored_change = b.stored_wh(sim.soc_pct or 0) - b.stored_wh(50)
    expected = t.battery_charge_wh * 0.95 - t.battery_discharge_wh / 0.95
    assert stored_change == pytest.approx(expected, abs=1e-6)
    assert t.losses_wh == pytest.approx(
        t.battery_charge_wh + 0 - t.battery_discharge_wh - stored_change, abs=1e-6
    )


def test_battery_saves_money_over_a_day() -> None:
    sim = Simulator(config(), MIDNIGHT)
    sim.advance(MIDNIGHT + timedelta(days=1))
    assert sim.totals.savings > 0
    assert sim.totals.self_consumed_pv_wh > 0


def test_soc_stays_within_limits_over_days() -> None:
    sim = Simulator(config(), MIDNIGHT)
    for hour in range(1, 24 * 3):
        sim.advance(MIDNIGHT + hour * HOUR)
        assert sim.soc_pct is not None
        assert 10 - 1e-6 <= sim.soc_pct <= 90 + 1e-6


def test_clock_going_back_is_ignored() -> None:
    sim = Simulator(config(), MIDNIGHT + HOUR)
    sim.advance(MIDNIGHT)
    assert sim.time == MIDNIGHT + HOUR
    assert sim.totals.load_wh == 0


def test_long_outage_is_not_replayed_beyond_one_day() -> None:
    sim = Simulator(config(), MIDNIGHT)
    sim.advance(MIDNIGHT + timedelta(days=10))
    assert sim.time == MIDNIGHT + timedelta(days=10)
    assert sim.totals.load_wh < 2 * 24 * 500 * 3  # about one day of load only


def test_snapshot_is_marked_as_simulated() -> None:
    sim = Simulator(config(), MIDNIGHT.replace(hour=12))
    snap = sim.snapshot()
    assert snap.has_simulated_data
    assert all(r.simulated for r in snap.readings.values())
    assert snap.get(Quantity.BATTERY_SOC) is not None


def test_without_battery_snapshot_has_no_battery_readings() -> None:
    sim = Simulator(config(battery=None), MIDNIGHT.replace(hour=12))
    sim.advance(MIDNIGHT.replace(hour=13))
    snap = sim.snapshot()
    assert sim.soc_pct is None
    assert snap.get(Quantity.BATTERY_SOC) is None
    assert snap.get(Quantity.BATTERY_POWER) is None


def test_status_reports_grid_limit() -> None:
    sim = Simulator(
        config(base_load_w=20000, battery=None, grid=GridLimits(max_import_w=5000)),
        MIDNIGHT,
    )
    sim.advance(MIDNIGHT + timedelta(minutes=5))
    assert sim.status is SimulationStatus.GRID_LIMIT_EXCEEDED


def test_time_of_use_prices() -> None:
    sim = Simulator(config(), MIDNIGHT)
    assert sim.prices_at(MIDNIGHT.replace(hour=2)).import_per_kwh == pytest.approx(0.6)
    assert sim.prices_at(MIDNIGHT.replace(hour=12)).import_per_kwh == pytest.approx(1.0)
    assert sim.prices_at(MIDNIGHT.replace(hour=18)).import_per_kwh == pytest.approx(1.4)
    assert sim.prices_at(MIDNIGHT.replace(hour=18)).export_per_kwh == pytest.approx(0.3)
    flat = Simulator(config(time_of_use=False), MIDNIGHT)
    assert flat.prices_at(MIDNIGHT.replace(hour=18)).import_per_kwh == 1.0


def test_snapshot_carries_the_current_price() -> None:
    sim = Simulator(config(), MIDNIGHT.replace(hour=18))
    price = sim.snapshot().get(Quantity.IMPORT_PRICE)
    assert price is not None
    assert price.value == pytest.approx(1.4)


def test_naive_start_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        Simulator(config(), MIDNIGHT.replace(tzinfo=None))

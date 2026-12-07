"""Tests for the optimiser (engine.optimizer) and its explanations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.models import BatterySpec, EnergySnapshot, GridLimits, Quantity, Reading
from engine.optimizer import (
    ActionKind,
    Forecast,
    Optimizer,
    Plan,
    Preferences,
    Strategy,
)
from engine.reasons import ReasonCode, explain

NOW = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
BATTERY = BatterySpec(
    capacity_wh=10000,
    max_charge_w=5000,
    max_discharge_w=5000,
    min_soc_pct=10,
    max_soc_pct=95,
)


def snapshot(
    *,
    pv: float = 0,
    load: float = 0,
    ev: float = 0,
    soc: float | None = 50,
    price: float | None = None,
    age: timedelta = timedelta(0),
) -> EnergySnapshot:
    def r(value: float) -> Reading:
        return Reading(value=value, measured_at=NOW - age, source="test")

    readings = {
        Quantity.PV_POWER: r(pv),
        Quantity.LOAD_POWER: r(load),
        Quantity.EV_POWER: r(ev),
    }
    if soc is not None:
        readings[Quantity.BATTERY_SOC] = r(soc)
    if price is not None:
        readings[Quantity.IMPORT_PRICE] = r(price)
    return EnergySnapshot(taken_at=NOW, readings=readings)


def plan(
    snap: EnergySnapshot,
    strategy: Strategy = Strategy.SELF_CONSUMPTION,
    *,
    battery: BatterySpec | None = BATTERY,
    grid: GridLimits | None = None,
    forecast: Forecast | None = None,
    **prefs: Any,
) -> Plan:
    optimizer = Optimizer(
        battery=battery,
        grid=grid or GridLimits(),
        preferences=Preferences(strategy=strategy, **prefs),
    )
    return optimizer.plan(snap, forecast)


def reasons(p: Plan) -> list[ReasonCode]:
    return [r.reason for r in p.recommendations]


# --- data quality ----------------------------------------------------------------


def test_missing_soc_gives_no_commands() -> None:
    p = plan(snapshot(pv=3000, load=500, soc=None))
    assert not p.data_ok
    assert reasons(p) == [ReasonCode.INSUFFICIENT_DATA]
    assert p.battery_setpoint_w is None
    assert "battery_soc" in p.recommendations[0].explain("en")


def test_stale_data_gives_no_commands() -> None:
    p = plan(snapshot(pv=3000, load=500, age=timedelta(minutes=10)))
    assert not p.data_ok
    assert not any(r.is_command for r in p.recommendations)
    assert "nieaktualne" in p.recommendations[0].explain("pl")


# --- self-consumption -------------------------------------------------------------


def test_surplus_charges_with_explanation() -> None:
    p = plan(snapshot(pv=4200, load=1300))
    assert p.battery_setpoint_w == 2900
    assert reasons(p) == [ReasonCode.CHARGE_FROM_PV_SURPLUS]
    text = p.recommendations[0].explain("pl")
    assert text == (
        "Ładowanie baterii mocą 2900 W z PV, ponieważ produkcja przewyższa zużycie."
    )


def test_surplus_above_charge_power_is_exported() -> None:
    p = plan(snapshot(pv=9000, load=1000))
    assert p.battery_setpoint_w == 5000
    assert reasons(p) == [
        ReasonCode.CHARGE_FROM_PV_SURPLUS,
        ReasonCode.EXPORT_PV_SURPLUS,
    ]
    assert p.recommendations[1].power_w == 3000
    assert not p.recommendations[1].is_command


def test_full_battery_exports_everything() -> None:
    p = plan(snapshot(pv=4000, load=1000, soc=95))
    assert p.battery_setpoint_w == 0
    assert ReasonCode.EXPORT_PV_SURPLUS in reasons(p)


def test_deficit_discharges() -> None:
    p = plan(snapshot(pv=0, load=1500, ev=500))
    assert p.battery_setpoint_w == -2000
    assert reasons(p) == [ReasonCode.DISCHARGE_TO_COVER_LOAD]


def test_empty_battery_holds() -> None:
    p = plan(snapshot(pv=0, load=1500, soc=10))
    assert p.battery_setpoint_w == 0
    assert reasons(p) == [ReasonCode.HOLD_RESERVE]


def test_small_imbalance_keeps_battery_idle() -> None:
    p = plan(snapshot(pv=1020, load=1000))
    assert p.battery_setpoint_w == 0
    assert reasons(p) == [ReasonCode.BATTERY_IDLE_BALANCED]


def test_no_battery_no_battery_commands() -> None:
    p = plan(snapshot(pv=4000, load=1000, soc=None), battery=None)
    assert p.data_ok
    assert p.battery_setpoint_w is None


# --- reserve -------------------------------------------------------------------------


def test_reserve_strategy_keeps_outage_reserve() -> None:
    below = plan(snapshot(load=2000, soc=25), Strategy.RESERVE, reserve_soc_pct=30)
    assert below.battery_setpoint_w == 0
    assert reasons(below) == [ReasonCode.HOLD_RESERVE]
    assert "30 %" in below.recommendations[0].explain("pl")

    above = plan(snapshot(load=2000, soc=60), Strategy.RESERVE, reserve_soc_pct=30)
    assert above.battery_setpoint_w == -2000


# --- cost ---------------------------------------------------------------------------

COST: dict[str, Any] = {"cheap_price": 0.5, "expensive_price": 1.2}


def test_cheap_energy_charges_from_grid() -> None:
    p = plan(snapshot(load=500, soc=40, price=0.4), Strategy.COST, **COST)
    assert p.battery_setpoint_w == 5000
    assert reasons(p) == [ReasonCode.CHARGE_FROM_GRID_CHEAP]
    assert "0.40/kWh" in p.recommendations[0].explain("en")


def test_cheap_energy_not_used_when_pv_will_fill_battery() -> None:
    forecast = Forecast(pv_remaining_wh=30000, load_remaining_wh=5000)
    p = plan(
        snapshot(pv=3000, load=500, soc=40, price=0.4),
        Strategy.COST,
        forecast=forecast,
        **COST,
    )
    assert reasons(p) == [ReasonCode.CHARGE_FROM_PV_SURPLUS]
    assert p.battery_setpoint_w == 2500


def test_expensive_energy_discharges() -> None:
    p = plan(snapshot(load=3000, soc=60, price=1.5), Strategy.COST, **COST)
    assert p.battery_setpoint_w == -3000
    assert reasons(p) == [ReasonCode.DISCHARGE_EXPENSIVE]
    assert "1.50/kWh" in p.recommendations[0].explain("en")


def test_medium_price_keeps_energy_for_expensive_hours() -> None:
    p = plan(snapshot(load=3000, soc=60, price=0.8), Strategy.COST, **COST)
    assert p.battery_setpoint_w == 0
    assert reasons(p) == [ReasonCode.HOLD_FOR_EXPENSIVE_HOURS]


def test_cost_without_thresholds_is_self_consumption() -> None:
    p = plan(snapshot(load=3000, soc=60, price=0.8), Strategy.COST)
    assert p.battery_setpoint_w == -3000


def test_cost_requires_price() -> None:
    p = plan(snapshot(load=3000, soc=60), Strategy.COST, **COST)
    assert not p.data_ok


def test_balanced_respects_reserve_when_expensive() -> None:
    p = plan(
        snapshot(load=3000, soc=25, price=1.5),
        Strategy.BALANCED,
        reserve_soc_pct=30,
        **COST,
    )
    assert p.battery_setpoint_w == 0
    assert reasons(p) == [ReasonCode.HOLD_RESERVE]


# --- EV ------------------------------------------------------------------------------


def test_ev_priority_gives_pv_surplus_to_ev_first() -> None:
    p = plan(snapshot(pv=6000, load=1000, ev=3000), Strategy.EV_PRIORITY)
    assert reasons(p)[0] is ReasonCode.CHARGE_FROM_PV_SURPLUS
    assert p.battery_setpoint_w == 2000
    assert ReasonCode.PV_SURPLUS_TO_EV in reasons(p)


def test_ev_priority_never_discharges_into_ev() -> None:
    p = plan(snapshot(pv=0, load=1000, ev=7000), Strategy.EV_PRIORITY)
    assert p.battery_setpoint_w == -1000


def test_ev_is_limited_by_grid_connection() -> None:
    p = plan(
        snapshot(load=4000, ev=11000, soc=10),
        grid=GridLimits(max_import_w=11000),
    )
    assert p.ev_limit_w == 7000
    ev_rec = next(r for r in p.recommendations if r.kind is ActionKind.EV_LIMIT)
    assert ev_rec.explain("pl") == (
        "Ograniczenie ładowania EV do 7000 W, aby nie przekroczyć limitu "
        "przyłącza 11000 W."
    )


# --- properties for every strategy -------------------------------------------------

power = st.floats(min_value=0, max_value=20000, allow_nan=False)


@settings(max_examples=300)
@given(
    strategy=st.sampled_from(list(Strategy)),
    pv=power,
    load=power,
    ev=power,
    soc=st.floats(min_value=0, max_value=100, allow_nan=False),
    price=st.floats(min_value=-1, max_value=3, allow_nan=False),
    max_import=st.none() | st.floats(min_value=1000, max_value=30000),
)
def test_every_plan_is_explainable_and_within_limits(
    strategy: Strategy,
    pv: float,
    load: float,
    ev: float,
    soc: float,
    price: float,
    max_import: float | None,
) -> None:
    p = plan(
        snapshot(pv=pv, load=load, ev=ev, soc=soc, price=price),
        strategy,
        grid=GridLimits(max_import_w=max_import),
        **COST,
    )
    assert p.data_ok
    assert p.recommendations
    for rec in p.recommendations:
        for language in ("en", "pl"):
            assert rec.explain(language)
    setpoint = p.battery_setpoint_w
    assert setpoint is not None
    assert -BATTERY.max_discharge_w <= setpoint <= BATTERY.max_charge_w
    if setpoint > 0:
        assert soc < BATTERY.max_soc_pct
    if setpoint < 0:
        assert soc > BATTERY.min_soc_pct
    if p.ev_limit_w is not None:
        assert 0 <= p.ev_limit_w <= ev


def test_all_reason_codes_have_both_languages() -> None:
    params: dict[str, object] = {"power": 1.0, "price": 1.0, "reserve": 1.0}
    params |= {"limit": 1.0, "soc": 1.0, "quantities": "x"}
    params |= {"failures": 3, "seconds": 5.0, "error": "x"}
    params |= {"later": 1.0, "peak": 1.0, "refill": 1.0, "cheaper": 0.5}
    for code in ReasonCode:
        assert explain(code, params, "en")
        assert explain(code, params, "pl")
        assert explain(code, params, "pl") != explain(code, params, "en")


def test_unknown_language_falls_back_to_english() -> None:
    params = {"power": 100.0}
    assert explain(ReasonCode.CHARGE_FROM_PV_SURPLUS, params, "de") == explain(
        ReasonCode.CHARGE_FROM_PV_SURPLUS, params, "en"
    )
    assert explain(ReasonCode.CHARGE_FROM_PV_SURPLUS, params, "pl-PL").startswith(
        "Ładowanie"
    )


@given(
    strategy=st.sampled_from([Strategy.RESERVE, Strategy.BALANCED, Strategy.MARKET]),
    reserve=st.floats(min_value=10, max_value=90),
    below=st.floats(min_value=0, max_value=1),
    pv=st.floats(min_value=0, max_value=8000),
    load=st.floats(min_value=0, max_value=8000),
    ev=st.floats(min_value=0, max_value=11000),
    price=st.floats(min_value=0, max_value=3),
)
def test_at_or_below_the_reserve_nothing_discharges(
    strategy: Strategy,
    reserve: float,
    below: float,
    pv: float,
    load: float,
    ev: float,
    price: float,
) -> None:
    p = plan(
        snapshot(pv=pv, load=load, ev=ev, soc=reserve * below, price=price),
        strategy,
        reserve_soc_pct=reserve,
        **COST,
    )
    assert p.battery_setpoint_w is not None
    assert p.battery_setpoint_w >= 0


@pytest.mark.parametrize(
    ("pv", "remaining", "buys"),
    [
        (4000, 30000, False),  # sunny afternoon: the sun fills the battery
        (4000, 3000, True),  # too little left today
        (0, 30000, True),  # night: the morning peak comes before the sun
    ],
)
def test_pv_forecast_alone_skips_buying_only_while_the_sun_shines(
    pv: float, remaining: float, buys: bool
) -> None:
    p = plan(
        snapshot(pv=pv, load=500, soc=40, price=0.4),
        Strategy.COST,
        forecast=Forecast(pv_remaining_wh=remaining),
        **COST,
    )
    assert (ReasonCode.CHARGE_FROM_GRID_CHEAP in reasons(p)) is buys
    if not buys:
        assert reasons(p)[0] is ReasonCode.CHARGE_FROM_PV_SURPLUS

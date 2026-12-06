"""Tests for the independent safety validator (engine.safety)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    InvalidDataError,
    InverterSpec,
    Quantity,
    Reading,
)
from engine.optimizer import (
    ActionKind,
    Optimizer,
    Plan,
    Preferences,
    Recommendation,
    Strategy,
)
from engine.reasons import ReasonCode
from engine.safety import CheckedAction, SafetyValidator, Verdict

NOW = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
BATTERY = BatterySpec(
    capacity_wh=10000,
    max_charge_w=5000,
    max_discharge_w=4000,
    min_soc_pct=10,
    max_soc_pct=95,
)


def snapshot(
    *,
    pv: float = 0,
    load: float = 1000,
    ev: float = 0,
    soc: float | None = 50,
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
    return EnergySnapshot(taken_at=NOW, readings=readings)


def battery_plan(power: float, kind: ActionKind = ActionKind.BATTERY) -> Plan:
    rec = Recommendation(
        kind=kind,
        power_w=power,
        reason=ReasonCode.CHARGE_FROM_PV_SURPLUS,
        params={"power": abs(power)},
    )
    return Plan(
        created_at=NOW,
        strategy=Strategy.SELF_CONSUMPTION,
        recommendations=(rec,),
        data_ok=True,
    )


def check(
    plan: Plan,
    snap: EnergySnapshot,
    *,
    battery: BatterySpec | None = BATTERY,
    grid: GridLimits | None = None,
) -> CheckedAction:
    validator = SafetyValidator(battery=battery, grid=grid or GridLimits())
    report = validator.validate(plan, snap)
    assert len(report.actions) == 1
    return report.actions[0]


def test_normal_command_is_approved() -> None:
    action = check(battery_plan(2000), snapshot(pv=4000))
    assert action.verdict is Verdict.APPROVED
    assert action.approved_power_w == 2000
    assert action.explain("pl") == "Zatwierdzone."


def test_charging_full_battery_is_rejected() -> None:
    action = check(battery_plan(1000), snapshot(pv=4000, soc=95))
    assert action.verdict is Verdict.REJECTED
    assert action.approved_power_w is None
    assert action.reason is ReasonCode.REJECTED_SOC_LIMIT


def test_discharging_empty_battery_is_rejected() -> None:
    action = check(battery_plan(-1000), snapshot(soc=10))
    assert action.verdict is Verdict.REJECTED
    assert "95" not in action.explain("en")


def test_power_is_clamped_to_battery_limit() -> None:
    action = check(battery_plan(-9000), snapshot(load=9000))
    assert action.verdict is Verdict.CLAMPED
    assert action.approved_power_w == -4000
    assert action.reason is ReasonCode.CLAMPED_TO_POWER_LIMIT


def _check_inverter(
    power: float, snap: EnergySnapshot, inverter: InverterSpec
) -> CheckedAction:
    validator = SafetyValidator(battery=BATTERY, grid=GridLimits(), inverter=inverter)
    return validator.validate(battery_plan(power), snap).actions[0]


def test_inverter_battery_port_limit_is_respected() -> None:
    inverter = InverterSpec(max_ac_power_w=10000, max_battery_power_w=2500)
    action = _check_inverter(-4000, snapshot(load=5000), inverter)
    assert action.verdict is Verdict.CLAMPED
    assert action.approved_power_w == -2500
    assert action.reason is ReasonCode.CLAMPED_TO_INVERTER_LIMIT
    assert "falownika" in action.explain("pl")


def test_discharge_only_fills_the_inverter_ac_headroom() -> None:
    inverter = InverterSpec(max_ac_power_w=5000)
    # PV 3 kW already uses 3 of the 5 kW AC: at most 2 kW more from storage.
    action = _check_inverter(-4000, snapshot(pv=3000, load=7000), inverter)
    assert action.approved_power_w == -2000
    # PV alone at the limit: no discharge at all.
    full = _check_inverter(-1000, snapshot(pv=5000, load=7000), inverter)
    assert full.approved_power_w == 0
    assert full.reason is ReasonCode.CLAMPED_TO_INVERTER_LIMIT


def test_grid_charging_is_limited_by_the_inverter_ac_rating() -> None:
    inverter = InverterSpec(max_ac_power_w=3000)
    action = _check_inverter(5000, snapshot(pv=500, load=500), inverter)
    assert action.approved_power_w == 3500  # 500 W PV + 3000 W through AC


def test_inverter_spec_is_validated() -> None:
    with pytest.raises(InvalidDataError):
        InverterSpec(max_ac_power_w=0)
    with pytest.raises(InvalidDataError):
        InverterSpec(max_ac_power_w=5000, max_battery_power_w=-1)


def test_grid_charging_is_clamped_to_connection_limit() -> None:
    action = check(
        battery_plan(5000),
        snapshot(load=8000),
        grid=GridLimits(max_import_w=11000),
    )
    assert action.verdict is Verdict.CLAMPED
    assert action.approved_power_w == 3000
    assert action.reason is ReasonCode.CLAMPED_TO_GRID_LIMIT


def test_discharge_is_clamped_to_export_limit() -> None:
    action = check(
        battery_plan(-4000),
        snapshot(pv=3000, load=1000),
        grid=GridLimits(max_export_w=0),
    )
    assert action.verdict is Verdict.CLAMPED
    assert action.approved_power_w == 0


def test_stale_data_rejects_command() -> None:
    action = check(battery_plan(1000), snapshot(pv=4000, age=timedelta(minutes=6)))
    assert action.verdict is Verdict.REJECTED
    assert action.reason is ReasonCode.REJECTED_STALE_DATA
    assert "battery_soc" in action.explain("en")


def test_missing_soc_rejects_command() -> None:
    action = check(battery_plan(1000), snapshot(pv=4000, soc=None))
    assert action.verdict is Verdict.REJECTED


def test_no_battery_rejects_battery_command() -> None:
    action = check(battery_plan(1000), snapshot(pv=4000), battery=None)
    assert action.reason is ReasonCode.REJECTED_NO_BATTERY


def test_negative_ev_limit_is_clamped_to_zero() -> None:
    action = check(battery_plan(-500, ActionKind.EV_LIMIT), snapshot())
    assert action.verdict is Verdict.CLAMPED
    assert action.approved_power_w == 0


def test_info_recommendations_are_not_commands() -> None:
    plan = battery_plan(100, ActionKind.INFO)
    report = SafetyValidator(battery=BATTERY, grid=GridLimits()).validate(
        plan, snapshot()
    )
    assert report.actions == ()


power = st.floats(min_value=0, max_value=20000, allow_nan=False)


@settings(max_examples=300)
@given(
    strategy=st.sampled_from(list(Strategy)),
    pv=power,
    load=power,
    ev=power,
    soc=st.floats(min_value=0, max_value=100, allow_nan=False),
    max_import=st.none() | st.floats(min_value=1000, max_value=30000),
    max_export=st.none() | st.floats(min_value=0, max_value=30000),
)
def test_nothing_unsafe_passes(
    strategy: Strategy,
    pv: float,
    load: float,
    ev: float,
    soc: float,
    max_import: float | None,
    max_export: float | None,
) -> None:
    """Whatever the optimiser recommends, executable commands are safe."""
    grid = GridLimits(max_import_w=max_import, max_export_w=max_export)
    snap = snapshot(pv=pv, load=load, ev=ev, soc=soc)
    optimizer = Optimizer(
        battery=BATTERY, grid=grid, preferences=Preferences(strategy=strategy)
    )
    report = SafetyValidator(battery=BATTERY, grid=grid).validate(
        optimizer.plan(snap), snap
    )
    for action in report.executable:
        p = action.approved_power_w
        assert p is not None
        if action.recommendation.kind is ActionKind.BATTERY:
            assert -BATTERY.max_discharge_w <= p <= BATTERY.max_charge_w
            if p > 0:
                assert soc < BATTERY.max_soc_pct
                if max_import is not None:
                    assert load + ev + p - pv <= max_import + 1e-6
            if p < 0:
                assert soc > BATTERY.min_soc_pct
                if max_export is not None:
                    assert load + ev + p - pv >= -max_export - 1e-6
        else:
            assert p >= 0

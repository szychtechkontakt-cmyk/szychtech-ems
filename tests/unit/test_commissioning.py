"""Tests for engine.commissioning (is the data from real sensors plausible?)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from engine.commissioning import (
    CommissioningMonitor,
    CommissioningReport,
    FindingCode,
    Verdict,
)
from engine.models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    Quantity,
    Reading,
)

START = datetime(2026, 6, 21, 10, 0, tzinfo=UTC)
MAX_AGE = timedelta(minutes=5)
STEP = timedelta(seconds=30)
BATTERY = BatterySpec(
    capacity_wh=10_000.0,
    max_charge_w=5_000.0,
    max_discharge_w=5_000.0,
    charge_efficiency=0.95,
    discharge_efficiency=0.95,
    min_soc_pct=10.0,
    max_soc_pct=100.0,
)
ALL = frozenset(
    {
        Quantity.PV_POWER,
        Quantity.LOAD_POWER,
        Quantity.GRID_POWER,
        Quantity.BATTERY_POWER,
        Quantity.BATTERY_SOC,
    }
)


def snapshot(
    at: datetime, values: dict[Quantity, float], age: timedelta = timedelta(0)
) -> EnergySnapshot:
    return EnergySnapshot(
        taken_at=at,
        readings={
            q: Reading(value=v, measured_at=at - age, source=f"sensor.{q.value}")
            for q, v in values.items()
        },
    )


def feed(
    samples: int = 80,
    *,
    grid_sign: float = 1.0,
    battery_sign: float = 1.0,
    soc_sign: float = 1.0,
    drop: set[Quantity] | None = None,
    wobble: bool = True,
) -> tuple[CommissioningMonitor, EnergySnapshot]:
    """A consistent house for ``samples`` steps, with chosen sign faults.

    The true flows obey ``pv + grid == load + battery``; the sensors report
    them with the given signs, as a mis-set integration would.
    """
    monitor = CommissioningMonitor()
    soc = 50.0
    last = snapshot(START, {})
    for i in range(samples):
        at = START + i * STEP
        pv = 3_000.0 + (400.0 * math.sin(i / 6) if wobble else 0.0)
        load = 900.0 + (250.0 * math.sin(i / 4) if wobble else 0.0)
        # True charge, then discharge: enough net energy to move the charge level.
        battery = 2_400.0 if i < samples * 3 // 4 else -800.0
        grid = load + battery - pv
        soc += battery * (STEP.total_seconds() / 3600.0) / BATTERY.capacity_wh * 100.0
        values = {
            Quantity.PV_POWER: pv,
            Quantity.LOAD_POWER: load,
            Quantity.GRID_POWER: grid_sign * grid,
            Quantity.BATTERY_POWER: battery_sign * battery,
            Quantity.BATTERY_SOC: 50.0 + soc_sign * (soc - 50.0),
        }
        for q in drop or ():
            values.pop(q, None)
        last = snapshot(at, values)
        monitor.add(last, MAX_AGE)
    return monitor, last


def check(
    monitor: CommissioningMonitor,
    last: EnergySnapshot,
    *,
    configured: frozenset[Quantity] = ALL,
    grid: GridLimits | None = None,
) -> CommissioningReport:
    return monitor.evaluate(
        last, configured=configured, max_age=MAX_AGE, battery=BATTERY, grid=grid
    )


def codes(report: CommissioningReport) -> set[FindingCode]:
    return {f.code for f in report.findings}


def test_consistent_data_is_ok() -> None:
    monitor, last = feed()
    report = check(monitor, last)
    assert report.verdict is Verdict.OK
    assert report.findings == ()
    assert report.balance_mismatch_w is not None
    assert report.balance_mismatch_w < 1.0


def test_too_little_data_means_collecting() -> None:
    monitor, last = feed(samples=5)
    report = check(monitor, last)
    assert report.verdict is Verdict.COLLECTING
    assert report.findings == ()


def test_flipped_grid_sign_is_found() -> None:
    monitor, last = feed(grid_sign=-1.0)
    report = check(monitor, last)
    assert report.verdict is Verdict.PROBLEM
    assert FindingCode.FLIP_GRID in codes(report)
    finding = next(f for f in report.findings if f.code is FindingCode.FLIP_GRID)
    assert finding.subject == "grid_power"
    assert finding.detail is not None
    assert float(finding.detail["after_w"]) < float(finding.detail["mismatch_w"])


def test_flipped_battery_sign_is_found() -> None:
    monitor, last = feed(battery_sign=-1.0)
    assert FindingCode.FLIP_BATTERY in codes(check(monitor, last))


def test_both_flipped_is_found_as_one_finding() -> None:
    monitor, last = feed(grid_sign=-1.0, battery_sign=-1.0)
    found = codes(check(monitor, last))
    assert FindingCode.FLIP_BOTH in found
    assert FindingCode.FLIP_GRID not in found


def test_unexplained_mismatch_is_a_warning_not_a_guess() -> None:
    """A load sensor in the wrong scale is not cured by any sign flip."""
    monitor = CommissioningMonitor()
    for i in range(80):
        at = START + i * STEP
        pv = 3_000.0 + 400.0 * math.sin(i / 6)
        load = 900.0 + 250.0 * math.sin(i / 4)
        battery = 500.0
        grid = load + battery - pv
        monitor.add(
            snapshot(
                at,
                {
                    Quantity.PV_POWER: pv,
                    Quantity.LOAD_POWER: load * 3.0,  # wrong scale
                    Quantity.GRID_POWER: grid,
                    Quantity.BATTERY_POWER: battery,
                },
            ),
            MAX_AGE,
        )
    report = monitor.evaluate(
        None,
        configured=ALL - {Quantity.BATTERY_SOC},
        max_age=MAX_AGE,
        battery=BATTERY,
    )
    assert FindingCode.BALANCE_MISMATCH in codes(report)
    assert not codes(report) & {
        FindingCode.FLIP_GRID,
        FindingCode.FLIP_BATTERY,
        FindingCode.FLIP_BOTH,
    }
    assert report.verdict is Verdict.WARNING


def test_a_sleeping_house_is_not_judged() -> None:
    """With almost no flow the balance means nothing; no false alarm."""
    monitor = CommissioningMonitor()
    for i in range(80):
        at = START + i * STEP
        monitor.add(
            snapshot(
                at,
                {
                    Quantity.PV_POWER: 0.0,
                    Quantity.LOAD_POWER: 80.0,
                    Quantity.GRID_POWER: -30.0,  # standby noise
                },
            ),
            MAX_AGE,
        )
    report = monitor.evaluate(None, configured=frozenset(), max_age=MAX_AGE)
    assert report.balance_mismatch_w is None
    assert FindingCode.BALANCE_MISMATCH not in codes(report)


def test_soc_moving_against_battery_power_is_found() -> None:
    """Battery power and charge level disagree even though the balance holds."""
    monitor, last = feed(soc_sign=-1.0, wobble=True)
    report = check(monitor, last)
    assert FindingCode.SOC_CONTRADICTS_POWER in codes(report)


def test_soc_that_follows_the_power_is_fine() -> None:
    monitor, last = feed()
    assert FindingCode.SOC_CONTRADICTS_POWER not in codes(check(monitor, last))


def test_frozen_load_is_found() -> None:
    monitor = CommissioningMonitor()
    for i in range(80):
        at = START + i * STEP
        pv = 3_000.0 + 400.0 * math.sin(i / 6)
        load = 900.0  # stuck
        monitor.add(
            snapshot(
                at,
                {
                    Quantity.PV_POWER: pv,
                    Quantity.LOAD_POWER: load,
                    Quantity.GRID_POWER: load - pv,
                },
            ),
            MAX_AGE,
        )
    report = monitor.evaluate(None, configured=frozenset(), max_age=MAX_AGE)
    frozen = [f for f in report.findings if f.code is FindingCode.FROZEN_SENSOR]
    assert [f.subject for f in frozen] == ["load_power"]


def test_frozen_zero_is_not_a_fault() -> None:
    monitor = CommissioningMonitor()
    for i in range(80):
        monitor.add(
            snapshot(
                START + i * STEP,
                {Quantity.PV_POWER: 0.0, Quantity.LOAD_POWER: 0.0},
            ),
            MAX_AGE,
        )
    report = monitor.evaluate(None, configured=frozenset(), max_age=MAX_AGE)
    assert FindingCode.FROZEN_SENSOR not in codes(report)


def test_stale_sensor_is_reported_with_its_age() -> None:
    monitor, last = feed()
    old = snapshot(
        last.taken_at + STEP,
        {Quantity.PV_POWER: 3_000.0, Quantity.GRID_POWER: 0.0},
        age=timedelta(minutes=12),
    )
    report = monitor.evaluate(old, configured=ALL, max_age=MAX_AGE, battery=BATTERY)
    stale = [f for f in report.findings if f.code is FindingCode.STALE_SENSOR]
    assert {f.subject for f in stale} == {"pv_power", "grid_power"}
    assert stale[0].detail is not None
    assert stale[0].detail["age_s"] == 720


def test_unit_mistake_is_implausible() -> None:
    """A sensor in W that really reports mW-scaled values (huge numbers)."""
    monitor = CommissioningMonitor()
    for i in range(30):
        monitor.add(
            snapshot(
                START + i * STEP,
                {Quantity.PV_POWER: 4_000_000.0 + i, Quantity.LOAD_POWER: 900.0},
            ),
            MAX_AGE,
        )
    report = monitor.evaluate(None, configured=frozenset(), max_age=MAX_AGE)
    implausible = [
        f for f in report.findings if f.code is FindingCode.IMPLAUSIBLE_POWER
    ]
    assert [f.subject for f in implausible] == ["pv_power"]
    assert report.verdict is Verdict.PROBLEM


def test_grid_far_above_the_connection_limit_is_implausible() -> None:
    monitor, last = feed()
    limits = GridLimits(max_import_w=800.0, max_export_w=800.0)
    report = check(monitor, last, grid=limits)
    assert FindingCode.IMPLAUSIBLE_POWER in codes(report)


def test_missing_sensors_are_only_information() -> None:
    monitor, last = feed()
    report = check(monitor, last, configured=frozenset({Quantity.PV_POWER}))
    missing = {
        f.subject for f in report.findings if f.code is FindingCode.MISSING_SENSOR
    }
    assert missing == {"grid_power", "load_power", "battery_power", "battery_soc"}
    assert report.verdict is Verdict.OK


def test_old_samples_leave_the_window() -> None:
    monitor, last = feed(samples=40, grid_sign=-1.0)
    later = last.taken_at + timedelta(hours=4)
    for i in range(80):
        at = later + i * STEP
        pv = 3_000.0 + 400.0 * math.sin(i / 6)
        load = 900.0 + 250.0 * math.sin(i / 4)
        monitor.add(
            snapshot(
                at,
                {
                    Quantity.PV_POWER: pv,
                    Quantity.LOAD_POWER: load,
                    Quantity.GRID_POWER: load - pv,
                },
            ),
            MAX_AGE,
        )
    report = monitor.evaluate(None, configured=frozenset(), max_age=MAX_AGE)
    assert report.verdict is Verdict.OK


def test_reset_forgets_everything() -> None:
    monitor, last = feed(grid_sign=-1.0)
    monitor.reset()
    assert check(monitor, last).verdict is Verdict.COLLECTING

"""Tests for the command gate (engine.control): modes, arming, stop, stale
data, communication failures, repeat protection and safe start."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from engine.adapters import AdapterError, CommandKind, DeviceCommand, SimulatedAdapter
from engine.control import (
    ARM_PHRASE,
    CommandGate,
    ControlError,
    ControlMode,
    GateReport,
    GateSettings,
    GateState,
)
from engine.models import EnergySnapshot, Quantity, Reading
from engine.optimizer import ActionKind, Recommendation
from engine.reasons import ReasonCode
from engine.safety import CheckedAction, SafetyReport, Verdict

NOW = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)


class FakeHardware(SimulatedAdapter):
    """A 'real' adapter for tests: records commands, can fail on demand."""

    @property
    def is_real_hardware(self) -> bool:
        return True


def snapshot(at: datetime = NOW) -> EnergySnapshot:
    reading = Reading(value=1000, measured_at=at, source="test")
    return EnergySnapshot(taken_at=at, readings={Quantity.LOAD_POWER: reading})


def report(
    power: float = -1500,
    *,
    verdict: Verdict = Verdict.APPROVED,
    kind: ActionKind = ActionKind.BATTERY,
    at: datetime = NOW,
) -> SafetyReport:
    rec = Recommendation(
        kind=kind,
        power_w=power,
        reason=ReasonCode.DISCHARGE_TO_COVER_LOAD,
        params={"power": abs(power)},
    )
    action = CheckedAction(
        recommendation=rec,
        verdict=verdict,
        approved_power_w=None if verdict is Verdict.REJECTED else power,
        reason=ReasonCode.REJECTED_SOC_LIMIT
        if verdict is Verdict.REJECTED
        else ReasonCode.APPROVED,
        params={"soc": 10} if verdict is Verdict.REJECTED else {"power": abs(power)},
    )
    return SafetyReport(checked_at=at, actions=(action,))


def run(
    gate: CommandGate,
    power: float = -1500,
    *,
    at: datetime = NOW,
    data_at: datetime | None = None,
    verdict: Verdict = Verdict.APPROVED,
) -> GateReport:
    return asyncio.run(
        gate.async_process(
            report(power, verdict=verdict, at=at),
            snapshot(data_at or at),
            at,
        )
    )


def only(result: GateReport) -> tuple[bool, ReasonCode]:
    assert len(result.outcomes) == 1
    return result.outcomes[0].sent, result.outcomes[0].reason


# --- modes ---------------------------------------------------------------------------


def test_monitoring_and_recommendation_never_send() -> None:
    for mode, reason in (
        (ControlMode.MONITORING, ReasonCode.NOT_SENT_MONITORING),
        (ControlMode.RECOMMENDATION, ReasonCode.NOT_SENT_RECOMMENDATION),
    ):
        hardware = FakeHardware()
        gate = CommandGate(mode=mode, real_adapter=hardware)
        assert only(run(gate)) == (False, reason)
        assert hardware.history == []
        assert gate.simulated.history == []


def test_simulated_control_reaches_only_the_simulated_device() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL, real_adapter=hardware)
    result = run(gate)
    assert only(result) == (True, ReasonCode.SENT_SIMULATED)
    assert gate.simulated.set_points == {CommandKind.BATTERY_POWER: -1500}
    assert hardware.history == []  # never the real device
    assert result.state is GateState.SIMULATING


def test_rejected_commands_are_reported_and_never_sent() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    assert only(run(gate, verdict=Verdict.REJECTED)) == (
        False,
        ReasonCode.REJECTED_SOC_LIMIT,
    )
    assert gate.simulated.history == []


# --- real control is never active by accident -----------------------------------


def test_real_control_without_an_adapter_cannot_be_armed() -> None:
    gate = CommandGate(mode=ControlMode.REAL_CONTROL)
    with pytest.raises(ControlError) as err:
        gate.arm(ARM_PHRASE)
    assert err.value.reason == "no_adapter"
    assert only(run(gate)) == (False, ReasonCode.BLOCKED_NO_ADAPTER)
    assert gate.state(NOW) is GateState.NO_ADAPTER


def test_real_control_needs_the_exact_phrase_and_the_mode() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    assert only(run(gate)) == (False, ReasonCode.BLOCKED_NOT_ARMED)
    for wrong in ("", "yes", "arm real control", "ARM REAL"):
        with pytest.raises(ControlError) as err:
            gate.arm(wrong)
        assert err.value.reason == "wrong_phrase"
    assert not gate.armed
    other = CommandGate(mode=ControlMode.SIMULATED_CONTROL, real_adapter=hardware)
    with pytest.raises(ControlError) as err:
        other.arm(ARM_PHRASE)
    assert err.value.reason == "not_real_mode"

    gate.arm(ARM_PHRASE)
    assert only(run(gate)) == (True, ReasonCode.SENT)
    assert hardware.set_points == {CommandKind.BATTERY_POWER: -1500}


def test_a_new_gate_is_never_armed_safe_state_after_restart() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    gate.arm(ARM_PHRASE)
    restarted = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    assert not restarted.armed
    assert only(run(restarted)) == (False, ReasonCode.BLOCKED_NOT_ARMED)


def test_a_simulated_adapter_is_refused_as_real_hardware() -> None:
    with pytest.raises(ValueError, match="real hardware"):
        CommandGate(real_adapter=SimulatedAdapter())


def test_changing_mode_disarms_and_releases() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    gate.arm(ARM_PHRASE)
    run(gate)
    gate.set_mode(ControlMode.RECOMMENDATION)
    assert not gate.armed
    result = run(gate, at=NOW + timedelta(seconds=30))
    assert result.released
    assert hardware.releases == 1
    gate.set_mode(ControlMode.REAL_CONTROL)
    assert only(run(gate, at=NOW + timedelta(seconds=60))) == (
        False,
        ReasonCode.BLOCKED_NOT_ARMED,
    )


# --- manual stop ---------------------------------------------------------------------


def test_manual_stop_blocks_everything_and_hands_back_control() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    run(gate)
    gate.stop()
    result = run(gate, at=NOW + timedelta(seconds=90))
    assert only(result) == (False, ReasonCode.BLOCKED_STOPPED)
    assert result.released
    assert gate.simulated.set_points == {}
    assert result.state is GateState.STOPPED
    gate.resume()
    assert only(run(gate, at=NOW + timedelta(seconds=200)))[0] is True


def test_stop_disarms_real_control_and_blocks_arming() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    gate.arm(ARM_PHRASE)
    gate.stop()
    assert not gate.armed
    with pytest.raises(ControlError) as err:
        gate.arm(ARM_PHRASE)
    assert err.value.reason == "stopped"
    gate.resume()
    assert not gate.armed  # resuming does not re-arm


# --- data and communication ----------------------------------------------------------


def test_nothing_is_sent_on_stale_data() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    old = NOW - timedelta(minutes=6)
    assert only(run(gate, data_at=old)) == (False, ReasonCode.BLOCKED_STALE_DATA)
    result = asyncio.run(gate.async_process(report(), None, NOW))
    assert only(result) == (False, ReasonCode.BLOCKED_STALE_DATA)
    assert gate.simulated.history == []


def test_repeated_failures_pause_commands_and_release() -> None:
    hardware = FakeHardware()
    gate = CommandGate(
        mode=ControlMode.REAL_CONTROL,
        real_adapter=hardware,
        settings=GateSettings(max_failures=3, retry_after=timedelta(minutes=5)),
    )
    gate.arm(ARM_PHRASE)
    run(gate)  # first command succeeds, the device is now under control
    hardware.fail_next = 3
    t = NOW
    for power in (-1000, -2000, -2500):  # different values: no duplicate skip
        t += timedelta(seconds=61)
        sent, reason = only(run(gate, power, at=t))
        assert (sent, reason) == (False, ReasonCode.SEND_FAILED)
    assert gate.failures == 3
    assert hardware.releases == 1  # control handed back when pausing
    t += timedelta(seconds=61)
    result = run(gate, -3000, at=t)
    assert only(result) == (False, ReasonCode.BLOCKED_COMM_FAILURE)
    assert result.state is GateState.COMM_FAILURE
    # After the pause the gate tries again and recovers.
    t += timedelta(minutes=6)
    assert only(run(gate, -3000, at=t)) == (True, ReasonCode.SENT)
    assert gate.failures == 0


def test_a_failed_release_is_retried() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    run(gate)
    gate.stop()
    gate.simulated.fail_next = 1
    first = run(gate, at=NOW + timedelta(seconds=10))
    assert not first.released
    second = run(gate, at=NOW + timedelta(seconds=20))
    assert second.released
    assert gate.simulated.set_points == {}


# --- repeat protection ---------------------------------------------------------------


def test_unchanged_set_points_are_not_repeated_until_refresh() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    assert only(run(gate, -1500))[0]
    assert only(run(gate, -1520, at=NOW + timedelta(seconds=30))) == (
        False,
        ReasonCode.SKIPPED_DUPLICATE,
    )
    refreshed = run(gate, -1500, at=NOW + timedelta(minutes=5))
    assert only(refreshed) == (True, ReasonCode.SENT_SIMULATED)
    assert len(gate.simulated.history) == 2


def test_increases_are_rate_limited_but_reductions_are_immediate() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    run(gate, -1500)
    sent, reason = only(run(gate, -3000, at=NOW + timedelta(seconds=10)))
    assert (sent, reason) == (False, ReasonCode.SKIPPED_RATE_LIMIT)
    assert only(run(gate, -500, at=NOW + timedelta(seconds=10)))[0] is True
    assert only(run(gate, -3000, at=NOW + timedelta(seconds=80)))[0] is True


def test_shutdown_disarms_and_hands_every_device_back() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    gate.arm(ARM_PHRASE)
    run(gate)
    assert hardware.set_points
    assert asyncio.run(gate.async_shutdown()) is True
    assert not gate.armed
    assert hardware.set_points == {}
    assert hardware.releases == 1


def test_shutdown_reports_a_device_that_could_not_be_released() -> None:
    hardware = FakeHardware()
    gate = CommandGate(mode=ControlMode.REAL_CONTROL, real_adapter=hardware)
    gate.arm(ARM_PHRASE)
    run(gate)
    hardware.fail_next = 1
    assert asyncio.run(gate.async_shutdown()) is False  # still under EMS control
    assert asyncio.run(gate.async_shutdown()) is True  # retry succeeds


def test_settings_are_validated() -> None:
    with pytest.raises(ValueError, match="max_failures"):
        GateSettings(max_failures=0)
    with pytest.raises(ValueError, match="min_interval"):
        GateSettings(
            min_interval=timedelta(minutes=10), refresh_interval=timedelta(minutes=1)
        )


def test_outcomes_explain_themselves_in_both_languages() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    outcome = run(gate).outcomes[0]
    assert "1500 W" in outcome.explain("en")
    assert "symulowanego" in outcome.explain("pl")


def test_ev_limits_go_through_the_same_gate() -> None:
    gate = CommandGate(mode=ControlMode.SIMULATED_CONTROL)
    rep = report(3700, kind=ActionKind.EV_LIMIT)
    result = asyncio.run(gate.async_process(rep, snapshot(), NOW))
    assert result.outcomes[0].kind is CommandKind.EV_LIMIT
    assert gate.simulated.set_points == {CommandKind.EV_LIMIT: 3700}


def test_device_commands_are_validated() -> None:
    with pytest.raises(ValueError, match="negative"):
        DeviceCommand(kind=CommandKind.EV_LIMIT, value_w=-1)
    with pytest.raises(ValueError, match="finite"):
        DeviceCommand(kind=CommandKind.BATTERY_POWER, value_w=float("nan"))


def test_simulated_adapter_failure_is_an_adapter_error() -> None:
    adapter = SimulatedAdapter()
    adapter.fail_next = 1
    with pytest.raises(AdapterError):
        asyncio.run(
            adapter.async_send(DeviceCommand(kind=CommandKind.EV_LIMIT, value_w=1))
        )

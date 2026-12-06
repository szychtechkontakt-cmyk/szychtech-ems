"""Command gate: the single place where a validated command may become an
action on a device.

Pipeline: optimiser (proposes) -> safety validator (checks limits, rejects or
clamps) -> command gate (decides whether to send at all) -> adapter (talks to
the device). The gate does not trust earlier stages to be sufficient on their
own; it adds the operational rules:

* operating mode: MONITORING and RECOMMENDATION never send anything,
  SIMULATED_CONTROL sends only to a simulated device, REAL_CONTROL needs a
  real device adapter AND an explicit arming with a confirmation phrase,
* manual stop: blocks every command and hands control back to the device,
* stale data: nothing is sent on data older than ``max_data_age``,
* communication failure: after ``max_failures`` failed sends in a row the
  gate pauses, hands control back and retries only after ``retry_after``,
* repeat protection: an unchanged set point is not sent again (dead band),
  except as a periodic refresh, and changes are rate limited; a reduction of
  power is always allowed at once,
* safe start: a new gate is never armed; arming is held in memory only, so
  after a Home Assistant restart real control is off until armed again.

None of this replaces hardware protection, the inverter's own limits or the
battery's BMS.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from .adapters.base import AdapterError, CommandKind, DeviceAdapter, DeviceCommand
from .adapters.simulated import SimulatedAdapter
from .models import EnergySnapshot
from .optimizer import ActionKind
from .reasons import ReasonCode, explain
from .safety import CheckedAction, SafetyReport, Verdict

# The exact phrase a user must type to arm real control.
ARM_PHRASE: Final = "ARM REAL CONTROL"


class ControlMode(StrEnum):
    """From the safest to the most powerful."""

    MONITORING = "monitoring"  # measure only
    RECOMMENDATION = "recommendation"  # explain what should be done
    SIMULATED_CONTROL = "simulated_control"  # act on a simulated device
    REAL_CONTROL = "real_control"  # act on hardware (armed explicitly)


class GateState(StrEnum):
    """What the gate is doing right now, for the user interface."""

    MONITORING = "monitoring"
    RECOMMENDING = "recommending"
    SIMULATING = "simulating"
    CONTROLLING = "controlling"
    STOPPED = "stopped"
    NOT_ARMED = "not_armed"
    NO_ADAPTER = "no_adapter"
    COMM_FAILURE = "comm_failure"


class ControlError(Exception):
    """A control request was refused (wrong phrase, no adapter, ...)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason  # machine-readable key, used for translations


@dataclass(frozen=True, slots=True, kw_only=True)
class GateSettings:
    min_interval: timedelta = timedelta(seconds=60)
    refresh_interval: timedelta = timedelta(minutes=5)
    deadband_w: float = 50.0
    max_failures: int = 3
    retry_after: timedelta = timedelta(minutes=5)
    max_data_age: timedelta = timedelta(minutes=5)

    def __post_init__(self) -> None:
        if self.deadband_w < 0 or self.max_failures < 1:
            raise ValueError("deadband_w >= 0 and max_failures >= 1 are required")
        if self.min_interval > self.refresh_interval:
            raise ValueError("min_interval must not exceed refresh_interval")


@dataclass(frozen=True, slots=True, kw_only=True)
class GateOutcome:
    """What happened to one command of the plan."""

    kind: CommandKind
    requested_w: float
    approved_w: float | None
    sent: bool
    reason: ReasonCode
    params: Mapping[str, object] = field(default_factory=dict)

    def explain(self, language: str = "en") -> str:
        return explain(self.reason, self.params, language)


@dataclass(frozen=True, slots=True, kw_only=True)
class GateReport:
    at: datetime
    mode: ControlMode
    state: GateState
    armed: bool
    stopped: bool
    adapter: str | None
    failures: int
    outcomes: tuple[GateOutcome, ...]
    released: bool = False

    @property
    def sent(self) -> tuple[GateOutcome, ...]:
        return tuple(o for o in self.outcomes if o.sent)


@dataclass(slots=True)
class _Sent:
    value_w: float
    at: datetime


def _kind(action: CheckedAction) -> CommandKind:
    if action.recommendation.kind is ActionKind.BATTERY:
        return CommandKind.BATTERY_POWER
    return CommandKind.EV_LIMIT


class CommandGate:
    """Decides, command by command, whether anything reaches a device."""

    def __init__(
        self,
        *,
        mode: ControlMode = ControlMode.MONITORING,
        real_adapter: DeviceAdapter | None = None,
        settings: GateSettings | None = None,
    ) -> None:
        if real_adapter is not None and not real_adapter.is_real_hardware:
            raise ValueError("real_adapter must drive real hardware")
        self.settings = settings or GateSettings()
        self.simulated = SimulatedAdapter()
        self._real = real_adapter
        self._mode = mode
        self._armed = False  # never armed at start (safe state after restart)
        self._stopped = False
        self._failures = 0
        self._paused_until: datetime | None = None
        self._last: dict[CommandKind, _Sent] = {}
        self._release_pending = False
        # Adapters that received commands, by object identity (two adapters
        # may share a name); they are handed back until each release works.
        self._touched: dict[int, DeviceAdapter] = {}

    # --- state ---------------------------------------------------------------

    @property
    def mode(self) -> ControlMode:
        return self._mode

    @property
    def armed(self) -> bool:
        return self._armed

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def failures(self) -> int:
        return self._failures

    @property
    def has_real_adapter(self) -> bool:
        return self._real is not None

    def _adapter(self) -> DeviceAdapter | None:
        if self._mode is ControlMode.SIMULATED_CONTROL:
            return self.simulated
        if self._mode is ControlMode.REAL_CONTROL:
            return self._real
        return None

    def set_mode(self, mode: ControlMode) -> None:
        """Change the mode. Any change disarms and hands devices back."""
        if mode is self._mode:
            return
        self._mode = mode
        self._armed = False
        self._release_pending = True
        self._last.clear()

    def arm(self, phrase: str) -> None:
        """Arm real control. Requires the mode, a real adapter and the phrase."""
        if self._mode is not ControlMode.REAL_CONTROL:
            raise ControlError("not_real_mode")
        if self._real is None:
            raise ControlError("no_adapter")
        if self._stopped:
            raise ControlError("stopped")
        if phrase.strip() != ARM_PHRASE:
            raise ControlError("wrong_phrase")
        self._armed = True

    def disarm(self) -> None:
        if self._armed:
            self._armed = False
            self._release_pending = True
            self._last.clear()

    def stop(self) -> None:
        """Manual stop: block everything and hand devices back."""
        self._stopped = True
        self._armed = False
        self._release_pending = True
        self._last.clear()

    def resume(self) -> None:
        """Lift a manual stop. Real control stays disarmed until armed again."""
        self._stopped = False

    async def async_shutdown(self) -> bool:
        """Disarm and hand every device back; used when the EMS is unloaded.

        Returns True if nothing is left under the EMS's control.
        """
        self._armed = False
        self._last.clear()
        await self._release_all()
        return not self._touched

    def state(self, now: datetime) -> GateState:
        if self._stopped:
            return GateState.STOPPED
        if self._mode is ControlMode.MONITORING:
            return GateState.MONITORING
        if self._mode is ControlMode.RECOMMENDATION:
            return GateState.RECOMMENDING
        if self._mode is ControlMode.REAL_CONTROL:
            if self._real is None:
                return GateState.NO_ADAPTER
            if not self._armed:
                return GateState.NOT_ARMED
        if self._paused(now):
            return GateState.COMM_FAILURE
        if self._mode is ControlMode.SIMULATED_CONTROL:
            return GateState.SIMULATING
        return GateState.CONTROLLING

    def _paused(self, now: datetime) -> bool:
        return self._paused_until is not None and now < self._paused_until

    # --- processing ----------------------------------------------------------

    async def _release_all(self) -> bool:
        """Hand every device that got commands back to its own logic."""
        released = False
        for key, adapter in list(self._touched.items()):
            try:
                await adapter.async_release()
            except AdapterError:
                continue  # stays in _touched: retried on the next update
            del self._touched[key]
            released = True
        self._release_pending = bool(self._touched)
        return released

    def _blocked(
        self, now: datetime, snapshot: EnergySnapshot | None
    ) -> tuple[ReasonCode, dict[str, object]] | None:
        """Why nothing may be sent at all right now (None = may send)."""
        if self._mode is ControlMode.MONITORING:
            return ReasonCode.NOT_SENT_MONITORING, {}
        if self._mode is ControlMode.RECOMMENDATION:
            return ReasonCode.NOT_SENT_RECOMMENDATION, {}
        if self._stopped:
            return ReasonCode.BLOCKED_STOPPED, {}
        if self._adapter() is None:
            return ReasonCode.BLOCKED_NO_ADAPTER, {}
        if self._mode is ControlMode.REAL_CONTROL and not self._armed:
            return ReasonCode.BLOCKED_NOT_ARMED, {}
        if self._paused(now):
            return ReasonCode.BLOCKED_COMM_FAILURE, {"failures": self._failures}
        if snapshot is None or now - snapshot.taken_at > self.settings.max_data_age:
            return ReasonCode.BLOCKED_STALE_DATA, {"quantities": "snapshot"}
        return None

    def _repeat_rule(
        self, kind: CommandKind, value: float, now: datetime
    ) -> tuple[ReasonCode, dict[str, object]] | None:
        last = self._last.get(kind)
        if last is None:
            return None
        age = now - last.at
        if abs(value - last.value_w) <= self.settings.deadband_w:
            if age < self.settings.refresh_interval:
                return ReasonCode.SKIPPED_DUPLICATE, {"power": abs(last.value_w)}
            return None  # periodic refresh of an unchanged set point
        if abs(value) < abs(last.value_w):
            return None  # reducing power is always allowed at once
        if age < self.settings.min_interval:
            wait = (self.settings.min_interval - age).total_seconds()
            return ReasonCode.SKIPPED_RATE_LIMIT, {"seconds": wait}
        return None

    async def async_process(
        self,
        report: SafetyReport | None,
        snapshot: EnergySnapshot | None,
        now: datetime,
    ) -> GateReport:
        """Apply the gate to the commands of one safety report."""
        released = False
        if self._release_pending or self._stopped:
            released = await self._release_all()

        outcomes: list[GateOutcome] = []
        blocked = self._blocked(now, snapshot)
        adapter = self._adapter()
        for action in report.actions if report is not None else ():
            kind = _kind(action)
            requested = action.recommendation.power_w
            if action.verdict is Verdict.REJECTED or action.approved_power_w is None:
                outcomes.append(
                    GateOutcome(
                        kind=kind,
                        requested_w=requested,
                        approved_w=None,
                        sent=False,
                        reason=action.reason,
                        params=action.params,
                    )
                )
                continue
            value = action.approved_power_w
            reason_params = blocked
            if (
                reason_params is None
                and adapter is not None
                and not adapter.supports(kind)
            ):
                reason_params = (ReasonCode.BLOCKED_NO_ADAPTER, {})
            if reason_params is None:
                reason_params = self._repeat_rule(kind, value, now)
            if reason_params is not None:
                reason, params = reason_params
                outcomes.append(
                    GateOutcome(
                        kind=kind,
                        requested_w=requested,
                        approved_w=value,
                        sent=False,
                        reason=reason,
                        params=params,
                    )
                )
                continue
            assert adapter is not None  # guaranteed by _blocked
            outcomes.append(await self._send(adapter, kind, requested, value, now))

        return GateReport(
            at=now,
            mode=self._mode,
            state=self.state(now),
            armed=self._armed,
            stopped=self._stopped,
            adapter=adapter.name if adapter is not None else None,
            failures=self._failures,
            outcomes=tuple(outcomes),
            released=released,
        )

    async def _send(
        self,
        adapter: DeviceAdapter,
        kind: CommandKind,
        requested: float,
        value: float,
        now: datetime,
    ) -> GateOutcome:
        try:
            await adapter.async_send(DeviceCommand(kind=kind, value_w=value))
        except AdapterError as err:
            self._failures += 1
            if self._failures >= self.settings.max_failures:
                self._paused_until = now + self.settings.retry_after
                self._last.clear()
                await self._release_all()
            return GateOutcome(
                kind=kind,
                requested_w=requested,
                approved_w=value,
                sent=False,
                reason=ReasonCode.SEND_FAILED,
                params={"error": str(err)},
            )
        self._failures = 0
        self._paused_until = None
        self._touched[id(adapter)] = adapter
        self._last[kind] = _Sent(value_w=value, at=now)
        simulated = not adapter.is_real_hardware
        return GateOutcome(
            kind=kind,
            requested_w=requested,
            approved_w=value,
            sent=True,
            reason=ReasonCode.SENT_SIMULATED if simulated else ReasonCode.SENT,
            params={"power": abs(value)},
        )

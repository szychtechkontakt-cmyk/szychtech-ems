"""Independent safety validator for optimiser plans.

The validator does not trust the optimiser. It re-checks every command in a
``Plan`` against fresh measurements and hard limits and returns a verdict:
APPROVED, CLAMPED (reduced to a safe value) or REJECTED. Only approved or
clamped commands may ever reach an executor.

Checks for a battery command:

* a battery is configured,
* SOC, PV and consumption readings are present and fresh,
* no charging at/above the maximum SOC, no discharging at/below the minimum,
* power within the battery's charge/discharge limits,
* power within the inverter's battery port and AC limits (if configured),
* the resulting grid import/export within the connection limits.

Checks for an EV limit: fresh data and a non-negative value.

This validator is a software layer only. It never replaces hardware
protection, the inverter's own limits or the battery's BMS.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from .models import BatterySpec, EnergySnapshot, GridLimits, InverterSpec, Quantity
from .optimizer import ActionKind, Plan, Recommendation
from .reasons import ReasonCode, explain

SOC_TOLERANCE_PCT: Final = 0.1


class Verdict(StrEnum):
    APPROVED = "approved"
    CLAMPED = "clamped"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckedAction:
    recommendation: Recommendation
    verdict: Verdict
    approved_power_w: float | None  # None when rejected
    reason: ReasonCode
    params: Mapping[str, object] = field(default_factory=dict)

    def explain(self, language: str = "en") -> str:
        return explain(self.reason, self.params, language)


@dataclass(frozen=True, slots=True, kw_only=True)
class SafetyReport:
    checked_at: datetime
    actions: tuple[CheckedAction, ...]

    @property
    def executable(self) -> tuple[CheckedAction, ...]:
        """Commands that passed (approved or clamped)."""
        return tuple(a for a in self.actions if a.verdict is not Verdict.REJECTED)

    @property
    def rejected(self) -> tuple[CheckedAction, ...]:
        return tuple(a for a in self.actions if a.verdict is Verdict.REJECTED)


class SafetyValidator:
    """Checks plans of one installation against its hard limits."""

    def __init__(
        self,
        *,
        battery: BatterySpec | None,
        grid: GridLimits,
        inverter: InverterSpec | None = None,
        max_data_age: timedelta = timedelta(minutes=5),
    ) -> None:
        self.battery = battery
        self.grid = grid
        self.inverter = inverter
        self.max_data_age = max_data_age

    def validate(self, plan: Plan, snapshot: EnergySnapshot) -> SafetyReport:
        checked = tuple(
            self._check(rec, snapshot) for rec in plan.recommendations if rec.is_command
        )
        return SafetyReport(checked_at=snapshot.taken_at, actions=checked)

    # --- internals ------------------------------------------------------------

    def _stale(
        self, snapshot: EnergySnapshot, required: frozenset[Quantity]
    ) -> frozenset[Quantity]:
        return frozenset(
            q for q in required if not snapshot.is_fresh(q, self.max_data_age)
        )

    def _check(self, rec: Recommendation, snapshot: EnergySnapshot) -> CheckedAction:
        if rec.kind is ActionKind.BATTERY:
            return self._check_battery(rec, snapshot)
        return self._check_ev_limit(rec, snapshot)

    def _reject(
        self, rec: Recommendation, reason: ReasonCode, **params: object
    ) -> CheckedAction:
        return CheckedAction(
            recommendation=rec,
            verdict=Verdict.REJECTED,
            approved_power_w=None,
            reason=reason,
            params=params,
        )

    def _check_battery(
        self, rec: Recommendation, snapshot: EnergySnapshot
    ) -> CheckedAction:
        battery = self.battery
        if battery is None:
            return self._reject(rec, ReasonCode.REJECTED_NO_BATTERY)

        required = frozenset(
            {Quantity.BATTERY_SOC, Quantity.PV_POWER, Quantity.LOAD_POWER}
        )
        stale = self._stale(snapshot, required)
        if stale:
            names = ", ".join(sorted(q.value for q in stale))
            return self._reject(rec, ReasonCode.REJECTED_STALE_DATA, quantities=names)

        age = self.max_data_age
        soc = snapshot.fresh_value(Quantity.BATTERY_SOC, age) or 0.0
        pv = snapshot.fresh_value(Quantity.PV_POWER, age) or 0.0
        load = snapshot.fresh_value(Quantity.LOAD_POWER, age) or 0.0
        ev = snapshot.fresh_value(Quantity.EV_POWER, age) or 0.0

        power = rec.power_w
        if power > 0 and soc >= battery.max_soc_pct - SOC_TOLERANCE_PCT:
            return self._reject(rec, ReasonCode.REJECTED_SOC_LIMIT, soc=soc)
        if power < 0 and soc <= battery.min_soc_pct + SOC_TOLERANCE_PCT:
            return self._reject(rec, ReasonCode.REJECTED_SOC_LIMIT, soc=soc)

        reason = ReasonCode.APPROVED
        limited = max(-battery.max_discharge_w, min(power, battery.max_charge_w))
        if limited != power:
            reason = ReasonCode.CLAMPED_TO_POWER_LIMIT

        inverter = self.inverter
        if inverter is not None:
            before = limited
            port = inverter.max_battery_power_w
            if port is not None:
                limited = max(-port, min(limited, port))
            # AC side of a hybrid inverter carries pv - battery (charging
            # from PV lowers it, discharging raises it).
            ac = inverter.max_ac_power_w
            if limited < 0 and pv - limited > ac:
                # Discharge only into the AC headroom left by PV (none if PV
                # alone already reaches the limit).
                limited = min(pv - ac, 0.0)
            if limited > 0 and limited - pv > ac:
                # Charging from the grid: at most the AC limit beyond PV.
                limited = pv + ac
            if limited != before:
                reason = ReasonCode.CLAMPED_TO_INVERTER_LIMIT

        grid_w = load + ev + limited - pv
        if (
            limited > 0
            and self.grid.max_import_w is not None
            and grid_w > self.grid.max_import_w
        ):
            limited = max(limited - (grid_w - self.grid.max_import_w), 0.0)
            reason = ReasonCode.CLAMPED_TO_GRID_LIMIT
        if (
            limited < 0
            and self.grid.max_export_w is not None
            and grid_w < -self.grid.max_export_w
        ):
            limited = min(limited + (-self.grid.max_export_w - grid_w), 0.0)
            reason = ReasonCode.CLAMPED_TO_GRID_LIMIT

        return CheckedAction(
            recommendation=rec,
            verdict=Verdict.APPROVED if limited == power else Verdict.CLAMPED,
            approved_power_w=limited,
            reason=reason,
            params={"power": abs(limited)},
        )

    def _check_ev_limit(
        self, rec: Recommendation, snapshot: EnergySnapshot
    ) -> CheckedAction:
        required = frozenset({Quantity.PV_POWER, Quantity.LOAD_POWER})
        stale = self._stale(snapshot, required)
        if stale:
            names = ", ".join(sorted(q.value for q in stale))
            return self._reject(rec, ReasonCode.REJECTED_STALE_DATA, quantities=names)
        power = max(rec.power_w, 0.0)
        return CheckedAction(
            recommendation=rec,
            verdict=Verdict.APPROVED if power == rec.power_w else Verdict.CLAMPED,
            approved_power_w=power,
            reason=ReasonCode.APPROVED
            if power == rec.power_w
            else ReasonCode.CLAMPED_TO_POWER_LIMIT,
            params={"power": power},
        )

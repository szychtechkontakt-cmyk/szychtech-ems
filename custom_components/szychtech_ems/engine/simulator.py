"""Deterministic energy-flow simulator of a virtual installation.

``dispatch`` is the physics of a single time step (pure function).
``Simulator`` advances a virtual installation through time in sub-steps of
at most ``SimulationConfig.max_step`` and accumulates energy and money.

Physics per step (powers in W, sign conventions as in ``models``):

* the battery covers the surplus or deficit (self-consumption) unless an
  explicit setpoint is given; it never charges and discharges at once,
* charging is limited by the charge power and by the room left below the
  maximum SOC, discharging by the discharge power and the energy above the
  minimum SOC, both including conversion efficiency,
* the grid takes the remainder; over the import limit the battery charging
  is reduced first, then EV charging; over the export limit the battery
  discharging is reduced first, then the surplus is stored in the battery,
  and PV is curtailed only as the last resort.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from .models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    InvalidDataError,
    Quantity,
    Reading,
    Tariff,
)
from .profiles import (
    ev_charging_w,
    household_load_w,
    pv_clear_sky_w,
    time_of_use_factor,
)
from .units import ensure_finite

SIMULATOR_SOURCE: Final = "szychtech_ems.simulator"
# A long outage is not replayed beyond this; the clock simply jumps.
MAX_CATCH_UP: Final = timedelta(days=1)


class SimulationStatus(StrEnum):
    """Outcome of the latest simulation step."""

    RUNNING = "running"
    GRID_LIMIT_EXCEEDED = "grid_limit_exceeded"


@dataclass(frozen=True, slots=True, kw_only=True)
class StepInputs:
    """Demand and production requested for one step, in W."""

    pv_w: float
    load_w: float
    ev_w: float = 0.0
    # Explicit battery power (+ charge / - discharge); None = self-consumption.
    battery_setpoint_w: float | None = None

    def __post_init__(self) -> None:
        for name in ("pv_w", "load_w", "ev_w"):
            if ensure_finite(getattr(self, name), name) < 0:
                raise InvalidDataError(f"{name} must not be negative")
        if self.battery_setpoint_w is not None:
            ensure_finite(self.battery_setpoint_w, "battery_setpoint_w")


@dataclass(frozen=True, slots=True, kw_only=True)
class PowerFlows:
    """Resulting average powers of one step, in W."""

    pv_w: float  # PV actually used (after curtailment)
    pv_curtailed_w: float
    load_w: float
    ev_w: float  # EV actually charged (after limiting)
    ev_curtailed_w: float
    grid_w: float  # + import / - export
    battery_w: float  # + charge / - discharge (AC side)
    losses_w: float  # battery conversion losses
    grid_limit_exceeded: bool = False

    @property
    def grid_import_w(self) -> float:
        return max(self.grid_w, 0.0)

    @property
    def grid_export_w(self) -> float:
        return max(-self.grid_w, 0.0)

    @property
    def battery_charge_w(self) -> float:
        return max(self.battery_w, 0.0)

    @property
    def battery_discharge_w(self) -> float:
        return max(-self.battery_w, 0.0)

    @property
    def self_consumed_pv_w(self) -> float:
        """PV used on site (house, EV, battery) rather than exported."""
        return max(self.pv_w - self.grid_export_w, 0.0)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(value, high))


def dispatch(
    inputs: StepInputs,
    *,
    battery: BatterySpec | None,
    soc_pct: float,
    grid: GridLimits,
    step: timedelta,
) -> PowerFlows:
    """Compute the power flows of one step of length ``step``."""
    hours = step.total_seconds() / 3600
    if hours <= 0:
        raise InvalidDataError(f"step must be positive, got {step}")

    pv, load, ev = inputs.pv_w, inputs.load_w, inputs.ev_w

    battery_w = 0.0
    max_charge = 0.0
    if battery is not None:
        max_charge = min(
            battery.max_charge_w,
            battery.headroom_wh(soc_pct) / (battery.charge_efficiency * hours),
        )
        max_discharge = min(
            battery.max_discharge_w,
            battery.usable_wh(soc_pct) * battery.discharge_efficiency / hours,
        )
        desired = (
            inputs.battery_setpoint_w
            if inputs.battery_setpoint_w is not None
            else pv - load - ev
        )
        battery_w = _clamp(desired, -max_discharge, max_charge)

    grid_w = load + ev + battery_w - pv
    ev_used = ev
    limit_exceeded = False

    if grid.max_import_w is not None and grid_w > grid.max_import_w:
        excess = grid_w - grid.max_import_w
        if battery_w > 0:  # stop charging the battery from the grid first
            cut = min(battery_w, excess)
            battery_w -= cut
            excess -= cut
        if excess > 0 and ev_used > 0:  # then slow down EV charging
            cut = min(ev_used, excess)
            ev_used -= cut
            excess -= cut
        grid_w = load + ev_used + battery_w - pv
        limit_exceeded = excess > 1e-9

    pv_used = pv
    if grid.max_export_w is not None and grid_w < -grid.max_export_w:
        excess = -grid.max_export_w - grid_w
        if battery_w < 0:  # keep energy in the battery rather than export it
            cut = min(-battery_w, excess)
            battery_w += cut
            excess -= cut
        if excess > 0 and battery_w < max_charge:  # store the surplus
            extra = min(max_charge - battery_w, excess)
            battery_w += extra
            excess -= extra
        if excess > 0:  # curtail PV only as the last resort
            curtail = min(excess, pv)
            pv_used = pv - curtail
        grid_w = load + ev_used + battery_w - pv_used

    losses_w = 0.0
    if battery is not None:
        losses_w = max(battery_w, 0.0) * (1 - battery.charge_efficiency) + max(
            -battery_w, 0.0
        ) * (1 / battery.discharge_efficiency - 1)

    return PowerFlows(
        pv_w=pv_used,
        pv_curtailed_w=pv - pv_used,
        load_w=load,
        ev_w=ev_used,
        ev_curtailed_w=ev - ev_used,
        grid_w=grid_w,
        battery_w=battery_w,
        losses_w=losses_w,
        grid_limit_exceeded=limit_exceeded,
    )


def next_soc_pct(
    battery: BatterySpec, soc_pct: float, battery_w: float, step: timedelta
) -> float:
    """State of charge after applying ``battery_w`` for ``step``."""
    hours = step.total_seconds() / 3600
    if battery_w >= 0:
        stored_delta = battery_w * hours * battery.charge_efficiency
    else:
        stored_delta = battery_w * hours / battery.discharge_efficiency
    stored = battery.stored_wh(soc_pct) + stored_delta
    return _clamp(battery.soc_pct(stored), 0.0, 100.0)


@dataclass(frozen=True, slots=True)
class EnergyTotals:
    """Accumulated energy in Wh and money in the tariff's currency."""

    pv_wh: float = 0.0
    load_wh: float = 0.0
    ev_wh: float = 0.0
    grid_import_wh: float = 0.0
    grid_export_wh: float = 0.0
    battery_charge_wh: float = 0.0
    battery_discharge_wh: float = 0.0
    losses_wh: float = 0.0
    pv_curtailed_wh: float = 0.0
    self_consumed_pv_wh: float = 0.0
    cost: float = 0.0
    # Cost of the same demand without battery and without any EMS action.
    baseline_cost: float = 0.0

    @property
    def savings(self) -> float:
        return self.baseline_cost - self.cost

    def add(
        self,
        flows: PowerFlows,
        inputs: StepInputs,
        prices: Tariff,
        step: timedelta,
    ) -> EnergyTotals:
        """Add one step; ``prices`` are the prices valid during the step."""
        hours = step.total_seconds() / 3600
        import_kwh = flows.grid_import_w * hours / 1000
        export_kwh = flows.grid_export_w * hours / 1000
        baseline_grid_kwh = (inputs.load_w + inputs.ev_w - inputs.pv_w) * hours / 1000
        baseline_cost = (
            baseline_grid_kwh * prices.import_per_kwh
            if baseline_grid_kwh >= 0
            else baseline_grid_kwh * prices.export_per_kwh
        )
        return EnergyTotals(
            pv_wh=self.pv_wh + flows.pv_w * hours,
            load_wh=self.load_wh + flows.load_w * hours,
            ev_wh=self.ev_wh + flows.ev_w * hours,
            grid_import_wh=self.grid_import_wh + flows.grid_import_w * hours,
            grid_export_wh=self.grid_export_wh + flows.grid_export_w * hours,
            battery_charge_wh=self.battery_charge_wh + flows.battery_charge_w * hours,
            battery_discharge_wh=(
                self.battery_discharge_wh + flows.battery_discharge_w * hours
            ),
            losses_wh=self.losses_wh + flows.losses_w * hours,
            pv_curtailed_wh=self.pv_curtailed_wh + flows.pv_curtailed_w * hours,
            self_consumed_pv_wh=(
                self.self_consumed_pv_wh + flows.self_consumed_pv_w * hours
            ),
            cost=self.cost
            + import_kwh * prices.import_per_kwh
            - export_kwh * prices.export_per_kwh,
            baseline_cost=self.baseline_cost + baseline_cost,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SimulationConfig:
    """Parameters of the virtual installation (internal units)."""

    pv_peak_w: float
    base_load_w: float
    tariff: Tariff
    battery: BatterySpec | None = None
    initial_soc_pct: float = 50.0
    grid: GridLimits = field(default_factory=GridLimits)
    ev_charger_w: float = 0.0
    ev_window_h: tuple[float, float] = (18.0, 22.0)
    sunrise_h: float = 6.0
    sunset_h: float = 20.0
    # Import price follows a time-of-use profile around tariff.import_per_kwh.
    time_of_use: bool = True
    max_step: timedelta = timedelta(minutes=1)

    def __post_init__(self) -> None:
        for name in ("pv_peak_w", "base_load_w", "ev_charger_w"):
            if ensure_finite(getattr(self, name), name) < 0:
                raise InvalidDataError(f"{name} must not be negative")
        if not 0.0 <= ensure_finite(self.initial_soc_pct, "initial_soc_pct") <= 100:
            raise InvalidDataError("initial_soc_pct must be within 0-100 %")
        if self.max_step <= timedelta(0):
            raise InvalidDataError("max_step must be positive")


class Simulator:
    """Advances a virtual installation through time. Deterministic."""

    def __init__(self, config: SimulationConfig, start: datetime) -> None:
        if start.tzinfo is None:
            raise InvalidDataError("start must be timezone-aware")
        self.config = config
        self._time = start
        self._soc_pct = config.initial_soc_pct
        self._totals = EnergyTotals()
        self._status = SimulationStatus.RUNNING
        # Set points from the simulated control mode; None = device's own logic.
        self._battery_setpoint_w: float | None = None
        self._ev_limit_w: float | None = None
        # Optional market prices (for example the RCE): called with the moment
        # and the configured tariff, returns the prices to use or None.
        self.price_provider: Callable[[datetime, Tariff], Tariff | None] | None = None
        self._flows = self._dispatch(self.inputs_at(start), config.max_step)

    def set_control(
        self, *, battery_setpoint_w: float | None, ev_limit_w: float | None
    ) -> None:
        """Apply set points of the simulated control mode (None releases)."""
        if battery_setpoint_w is not None:
            ensure_finite(battery_setpoint_w, "battery_setpoint_w")
        if ev_limit_w is not None and ensure_finite(ev_limit_w, "ev_limit_w") < 0:
            raise InvalidDataError("ev_limit_w must not be negative")
        self._battery_setpoint_w = battery_setpoint_w
        self._ev_limit_w = ev_limit_w

    @property
    def battery_setpoint_w(self) -> float | None:
        return self._battery_setpoint_w

    @property
    def ev_limit_w(self) -> float | None:
        return self._ev_limit_w

    @property
    def time(self) -> datetime:
        return self._time

    @property
    def soc_pct(self) -> float | None:
        return self._soc_pct if self.config.battery is not None else None

    @property
    def totals(self) -> EnergyTotals:
        return self._totals

    @property
    def flows(self) -> PowerFlows:
        return self._flows

    @property
    def status(self) -> SimulationStatus:
        return self._status

    def inputs_at(self, when: datetime) -> StepInputs:
        """Production and demand of the virtual installation at ``when``."""
        cfg = self.config
        ev = ev_charging_w(when, cfg.ev_charger_w, *cfg.ev_window_h)
        if self._ev_limit_w is not None:
            ev = min(ev, self._ev_limit_w)
        return StepInputs(
            pv_w=pv_clear_sky_w(when, cfg.pv_peak_w, cfg.sunrise_h, cfg.sunset_h),
            load_w=household_load_w(when, cfg.base_load_w),
            ev_w=ev,
            battery_setpoint_w=self._battery_setpoint_w,
        )

    def _tariff_at(self, when: datetime) -> Tariff:
        """The configured tariff (with the time of use factor, if enabled)."""
        tariff = self.config.tariff
        if not self.config.time_of_use:
            return tariff
        return Tariff(
            import_per_kwh=tariff.import_per_kwh * time_of_use_factor(when),
            export_per_kwh=tariff.export_per_kwh,
            currency=tariff.currency,
        )

    def prices_at(self, when: datetime) -> Tariff:
        """Energy prices valid at ``when``. A market price provider gets the
        configured tariff and may replace it; None keeps the tariff."""
        base = self._tariff_at(when)
        if self.price_provider is not None:
            market = self.price_provider(when, base)
            if market is not None:
                return market
        return base

    def _dispatch(self, inputs: StepInputs, step: timedelta) -> PowerFlows:
        return dispatch(
            inputs,
            battery=self.config.battery,
            soc_pct=self._soc_pct,
            grid=self.config.grid,
            step=step,
        )

    def advance(self, now: datetime) -> None:
        """Simulate from the current time up to ``now`` in sub-steps."""
        if now <= self._time:
            return  # clock did not move forward (or jumped back): no-op
        if now - self._time > MAX_CATCH_UP:
            self._time = now - MAX_CATCH_UP
        while self._time < now:
            step = min(self.config.max_step, now - self._time)
            middle = self._time + step / 2
            inputs = self.inputs_at(middle)
            flows = self._dispatch(inputs, step)
            if self.config.battery is not None:
                self._soc_pct = next_soc_pct(
                    self.config.battery, self._soc_pct, flows.battery_w, step
                )
            self._totals = self._totals.add(flows, inputs, self.prices_at(middle), step)
            self._flows = flows
            self._time += step
        self._status = (
            SimulationStatus.GRID_LIMIT_EXCEEDED
            if self._flows.grid_limit_exceeded
            else SimulationStatus.RUNNING
        )

    def snapshot(self) -> EnergySnapshot:
        """Current state as an ``EnergySnapshot`` marked as simulated."""
        flows = self._flows

        def sim(value: float) -> Reading:
            return Reading(
                value=value,
                measured_at=self._time,
                source=SIMULATOR_SOURCE,
                simulated=True,
            )

        readings = {
            Quantity.PV_POWER: sim(flows.pv_w),
            Quantity.LOAD_POWER: sim(flows.load_w),
            Quantity.GRID_POWER: sim(flows.grid_w),
            Quantity.EV_POWER: sim(flows.ev_w),
            Quantity.IMPORT_PRICE: sim(self.prices_at(self._time).import_per_kwh),
            Quantity.EXPORT_PRICE: sim(self.prices_at(self._time).export_per_kwh),
        }
        if self.config.battery is not None:
            readings[Quantity.BATTERY_POWER] = sim(flows.battery_w)
            readings[Quantity.BATTERY_SOC] = sim(self._soc_pct)
        return EnergySnapshot(taken_at=self._time, readings=readings)


__all__ = [
    "EnergyTotals",
    "PowerFlows",
    "SimulationConfig",
    "SimulationStatus",
    "Simulator",
    "StepInputs",
    "dispatch",
    "next_soc_pct",
]

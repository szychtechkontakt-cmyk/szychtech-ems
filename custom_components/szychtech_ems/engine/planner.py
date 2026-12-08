"""The next hours ahead: day plan, strategy comparison and device windows.

The plan replays the real ``Optimizer`` hour by hour against expected PV,
consumption and prices, and moves a virtual battery with the same ``dispatch``
the simulator uses. It is an estimate: it is only as good as those expectations,
and it never sends anything.

Car charging is taken as given: a recommended pause is not applied, because the
postponed energy would silently disappear from the comparison.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Final

from .models import BatterySpec, EnergySnapshot, GridLimits, Quantity, Reading
from .optimizer import Forecast, Optimizer, Preferences, Strategy
from .prices import PriceOutlook
from .reasons import ReasonCode
from .simulator import StepInputs, dispatch, next_soc_pct

STEP: Final = timedelta(hours=1)
SOURCE: Final = "planner"


@dataclass(frozen=True, slots=True, kw_only=True)
class HourInput:
    """What is expected in one hour. ``start`` is local, aware time."""

    start: datetime
    pv_w: float
    load_w: float
    ev_w: float
    import_price: float
    export_price: float
    outlook: PriceOutlook | None = None  # market prices as seen from this hour


@dataclass(frozen=True, slots=True, kw_only=True)
class PlanStep:
    start: datetime
    pv_w: float
    load_w: float
    ev_w: float
    import_price: float
    export_price: float
    battery_w: float  # + charging / - discharging
    grid_w: float  # + import / - export
    soc_pct: float  # at the end of the hour
    reason: ReasonCode | None


@dataclass(frozen=True, slots=True, kw_only=True)
class DayPlan:
    strategy: Strategy
    steps: tuple[PlanStep, ...]
    energy_cost: float  # bought minus sold
    wear_cost: float  # battery wear of the discharged energy
    stored_value: float  # worth of the change of the energy left in the battery

    @property
    def result(self) -> float:
        """Cost of the period, comparable between strategies: lower is better."""
        return self.energy_cost + self.wear_cost - self.stored_value


def dear_deficit_wh(
    hours: Sequence[HourInput], expensive_price: float | None
) -> float | None:
    """Energy that has to be stored now for the coming dear hours, after what
    the sun brings in between.

    None without a threshold or without any dear hour ahead: then nothing is
    known about what buying now would serve (a price read from a
    sensor looks the same in every future hour), and the plain rules apply."""
    if expensive_price is None or not any(
        h.import_price >= expensive_price for h in hours
    ):
        return None
    # Backwards: a dear shortage adds to what has to be stored before it, and a
    # surplus takes off only as much as it really brings.
    needed = 0.0
    for hour in reversed(hours):
        lack = (hour.load_w + hour.ev_w - hour.pv_w) * STEP.total_seconds() / 3600
        if lack < 0:
            needed = max(needed + lack, 0.0)
        elif hour.import_price >= expensive_price:
            needed += lack
    return needed


def _day_energy(hours: Sequence[HourInput], day_offset: int) -> float | None:
    day = hours[0].start.date() + timedelta(days=day_offset)
    values = [h.pv_w for h in hours if h.start.date() == day]
    return sum(values) * STEP.total_seconds() / 3600 if values else None


def _snapshot(hour: HourInput, soc_pct: float) -> EnergySnapshot:
    values = {
        Quantity.PV_POWER: hour.pv_w,
        Quantity.LOAD_POWER: hour.load_w,
        Quantity.EV_POWER: hour.ev_w,
        Quantity.BATTERY_SOC: soc_pct,
        Quantity.IMPORT_PRICE: hour.import_price,
    }
    return EnergySnapshot(
        taken_at=hour.start,
        readings={
            quantity: Reading(value=value, measured_at=hour.start, source=SOURCE)
            for quantity, value in values.items()
        },
    )


def simulate_day(
    hours: Sequence[HourInput],
    *,
    preferences: Preferences,
    battery: BatterySpec,
    grid: GridLimits,
    soc_pct: float,
    wear_per_kwh: float = 0.0,
    know_load: bool = True,
) -> DayPlan:
    """Replay the optimiser over ``hours`` starting at ``soc_pct``. Without a
    real consumption forecast (``know_load``) the cost rules do not rely on it."""
    optimizer = Optimizer(battery=battery, grid=grid, preferences=preferences)
    hours_h = STEP.total_seconds() / 3600
    soc = soc_pct
    steps: list[PlanStep] = []
    energy_cost = 0.0
    discharged_kwh = 0.0
    for index, hour in enumerate(hours):
        ahead = hours[index:]
        plan = optimizer.plan(
            _snapshot(hour, soc),
            forecast=Forecast(
                pv_remaining_wh=_day_energy(ahead, 0),
                pv_tomorrow_wh=_day_energy(ahead, 1),
                dear_deficit_wh=(
                    dear_deficit_wh(ahead, preferences.expensive_price)
                    if know_load
                    else None
                ),
            ),
            outlook=hour.outlook,
        )
        setpoint = plan.battery_setpoint_w
        if setpoint is not None and setpoint < 0:
            # A whole hour at this power must still respect the reserve.
            above = max(soc - optimizer.floor_soc(), 0.0) / 100 * battery.capacity_wh
            setpoint = max(setpoint, -above * battery.discharge_efficiency / hours_h)
        flows = dispatch(
            StepInputs(
                pv_w=hour.pv_w,
                load_w=hour.load_w,
                ev_w=hour.ev_w,
                battery_setpoint_w=0.0 if setpoint is None else setpoint,
            ),
            battery=battery,
            soc_pct=soc,
            grid=grid,
            step=STEP,
        )
        soc = next_soc_pct(battery, soc, flows.battery_w, STEP)
        energy_cost += (
            flows.grid_import_w * hour.import_price
            - flows.grid_export_w * hour.export_price
        ) * (hours_h / 1000)
        discharged_kwh += flows.battery_discharge_w * hours_h / 1000
        primary = plan.primary
        steps.append(
            PlanStep(
                start=hour.start,
                pv_w=flows.pv_w,
                load_w=flows.load_w,
                ev_w=flows.ev_w,
                import_price=hour.import_price,
                export_price=hour.export_price,
                battery_w=flows.battery_w,
                grid_w=flows.grid_w,
                soc_pct=soc,
                reason=primary.reason if primary is not None else None,
            )
        )
    average_import = sum(h.import_price for h in hours) / len(hours) if hours else 0.0
    delta_kwh = (soc - soc_pct) / 100 * battery.capacity_wh / 1000
    return DayPlan(
        strategy=preferences.strategy,
        steps=tuple(steps),
        energy_cost=energy_cost,
        wear_cost=discharged_kwh * wear_per_kwh,
        stored_value=delta_kwh * battery.discharge_efficiency * average_import,
    )


def compare_strategies(
    hours: Sequence[HourInput],
    *,
    preferences: Preferences,
    battery: BatterySpec,
    grid: GridLimits,
    soc_pct: float,
    wear_per_kwh: float = 0.0,
    know_load: bool = True,
) -> dict[Strategy, DayPlan]:
    """The same hours, battery and settings under every strategy."""
    return {
        strategy: simulate_day(
            hours,
            preferences=replace(preferences, strategy=strategy),
            battery=battery,
            grid=grid,
            soc_pct=soc_pct,
            wear_per_kwh=wear_per_kwh,
            know_load=know_load,
        )
        for strategy in Strategy
    }


def best_strategy(plans: dict[Strategy, DayPlan], current: Strategy) -> Strategy:
    """The cheapest strategy; the current one wins unless clearly beaten."""
    best = min(plans, key=lambda s: plans[s].result)
    if plans[current].result - plans[best].result < 0.01:
        return current
    return best


def cost_without_battery(hours: Sequence[HourInput]) -> float:
    """The same hours with no storage at all, for the saving figure."""
    total = 0.0
    for hour in hours:
        net = hour.load_w + hour.ev_w - hour.pv_w
        price = hour.import_price if net > 0 else hour.export_price
        total += net * price * STEP.total_seconds() / 3600 / 1000
    return total


# --- device windows -------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class Device:
    key: str
    power_w: float
    hours: int


# Typical values; they only rank the hours, so the exact power matters little.
DEVICES: Final = (
    Device(key="boiler", power_w=2000.0, hours=3),
    Device(key="washer", power_w=800.0, hours=2),
    Device(key="dishwasher", power_w=1200.0, hours=2),
    Device(key="heat_pump", power_w=1500.0, hours=4),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Window:
    start: datetime
    end: datetime
    cost: float
    cost_now: float  # starting in the first hour instead

    @property
    def saving(self) -> float:
        return self.cost_now - self.cost


def _device_cost(hour: HourInput, power_w: float) -> float:
    """Cost of running the device in this hour: surplus sun costs only the sale
    it replaces, the rest is bought."""
    surplus = max(hour.pv_w - hour.load_w - hour.ev_w, 0.0)
    from_sun = min(power_w, surplus)
    money = (power_w - from_sun) * hour.import_price + from_sun * hour.export_price
    return money * STEP.total_seconds() / 3600 / 1000


def best_window(hours: Sequence[HourInput], device: Device) -> Window | None:
    """The cheapest stretch of ``device.hours`` consecutive hours."""
    if len(hours) < device.hours:
        return None
    costs = [_device_cost(hour, device.power_w) for hour in hours]
    sums = [
        sum(costs[first : first + device.hours])
        for first in range(len(hours) - device.hours + 1)
    ]
    first = min(range(len(sums)), key=sums.__getitem__)  # earliest on a tie
    return Window(
        start=hours[first].start,
        end=hours[first + device.hours - 1].start + STEP,
        cost=sums[first],
        cost_now=sums[0],
    )

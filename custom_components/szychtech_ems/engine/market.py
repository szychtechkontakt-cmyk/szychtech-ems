"""Price-driven battery decisions of the MARKET strategy.

Given the prices now and in the coming hours (``PriceOutlook``) and the state
of the installation, ``decide`` picks one battery action with its reason, or
None when the prices give no reason to deviate from plain self-consumption.

The economics, per kWh and including the battery's round trip efficiency:

* Storing a kWh is worth what it fetches later: the best later sale price or
  the best later purchase price it avoids, times the round trip efficiency.
* PV surplus is stored when that value beats selling it now by at least the
  minimum spread, otherwise it is sold now. A sale price of zero or below
  (a negative RCE earns nothing) always means: store, if there is room.
* The battery sells to the grid only near the best price of the window, and
  only if refilling it later costs clearly less (the cheapest purchase price
  ahead divided by the round trip efficiency, plus the spread).
* The battery is charged from the grid only when the price is among the
  cheapest ahead and the stored energy is worth more later by the spread.
* In a deficit the battery is held back when a clearly higher purchase price
  is coming.

The result is a recommendation. The safety validator and the command gate
still decide what may be done, including the grid connection limits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from .models import BatterySpec
from .prices import PriceOutlook
from .reasons import ReasonCode

# Below this the battery stays idle, so it does not flap around zero.
MIN_POWER_W: Final = 50.0

# PV is expected to refill the battery for free when the energy still to come
# (today's remainder plus tomorrow) is at least this many times what the
# battery can take, the house using the rest. Never less than this share of the
# capacity counts as "the room to refill".
PV_FILL_FACTOR: Final = 2.0
MIN_REFILL_SHARE: Final = 0.25


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketInput:
    net_w: float  # PV production minus house and EV demand, + surplus
    pv_w: float
    load_w: float
    ev_w: float
    battery: BatterySpec
    can_charge_w: float  # already limited by the charge window of the battery
    can_discharge_w: float  # already limited by the reserve and minimum charge
    outlook: PriceOutlook
    export_limit_w: float | None
    import_limit_w: float | None
    headroom_wh: float = 0.0  # room left in the battery below its maximum charge
    pv_ahead_wh: float | None = None  # PV still expected today plus tomorrow


def pv_will_refill(inp: MarketInput) -> bool:
    """True when the PV forecast says the battery will be refilled for free."""
    if inp.pv_ahead_wh is None:
        return False
    room = max(inp.headroom_wh, MIN_REFILL_SHARE * inp.battery.capacity_wh)
    return inp.pv_ahead_wh >= PV_FILL_FACTOR * room


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketDecision:
    power_w: float  # + charge / - discharge, 0 idle
    reason: ReasonCode
    params: dict[str, object] = field(default_factory=dict)


def _export_headroom_w(inp: MarketInput) -> float:
    """Discharge power that still keeps the grid export within its limit."""
    if inp.export_limit_w is None:
        return inp.can_discharge_w
    return min(
        inp.can_discharge_w, inp.export_limit_w + inp.load_w + inp.ev_w - inp.pv_w
    )


def decide(inp: MarketInput) -> MarketDecision | None:
    outlook = inp.outlook
    battery = inp.battery
    eta = battery.charge_efficiency * battery.discharge_efficiency
    later_export = max(outlook.export_later, default=0.0)
    later_import = outlook.max_import_later or 0.0
    later_value = eta * max(later_export, later_import)
    refills_free = pv_will_refill(inp)
    spread = outlook.cycle_spread  # beaten by anything that cycles the battery

    # 1. Sell from the battery at the peak of the window.
    if inp.can_discharge_w > 0 and outlook.export_now > 0 and outlook.export_is_peak:
        cheapest = outlook.min_import_later
        if refills_free:
            # PV will refill it: the energy costs what its surplus would fetch.
            refill: float | None = min(outlook.export_later, default=0.0) / eta
        else:
            refill = None if cheapest is None else cheapest / eta
        if refill is not None and outlook.export_now - refill >= spread:
            power = min(inp.can_discharge_w, _export_headroom_w(inp))
            if power > MIN_POWER_W:
                return MarketDecision(
                    power_w=-power,
                    reason=ReasonCode.SELL_FROM_BATTERY_PEAK,
                    params={
                        "price": outlook.export_now,
                        "peak": outlook.max_export_window,
                        "refill": refill,
                    },
                )

    # 2. PV surplus: store it or sell it now.
    if inp.net_w > MIN_POWER_W:
        if outlook.export_raw_mwh <= 0:
            price = outlook.export_raw_mwh / 1000.0
            if inp.can_charge_w > 0:
                return MarketDecision(
                    power_w=min(inp.net_w, inp.can_charge_w),
                    reason=ReasonCode.CHARGE_AVOID_EXPORT,
                    params={"price": price},
                )
            if outlook.export_raw_mwh < 0:
                return MarketDecision(
                    power_w=0.0,
                    reason=ReasonCode.EXPORT_AT_NEGATIVE_PRICE,
                    params={"price": price, "power": inp.net_w},
                )
            return None
        if inp.can_charge_w <= 0:
            return None  # full: nothing to decide, the surplus is exported
        if later_value - outlook.export_now >= spread:
            return MarketDecision(
                power_w=min(inp.net_w, inp.can_charge_w),
                reason=ReasonCode.STORE_FOR_LATER,
                params={"price": outlook.export_now, "later": later_value},
            )
        return MarketDecision(
            power_w=0.0,
            reason=ReasonCode.SELL_PV_NOW,
            params={"price": outlook.export_now, "later": later_value},
        )

    # 3. No surplus: charge from the grid when it is cheap and pays off later.
    if (
        inp.can_charge_w > 0
        and not refills_free  # no point buying what the sun will bring for free
        and outlook.import_now is not None
        and outlook.import_is_cheap
        and later_value - outlook.import_now >= spread
    ):
        power = inp.can_charge_w
        if inp.import_limit_w is not None:
            power = min(power, inp.import_limit_w - (inp.load_w + inp.ev_w - inp.pv_w))
        if power > MIN_POWER_W:
            return MarketDecision(
                power_w=power,
                reason=ReasonCode.CHARGE_FROM_GRID_FOR_PEAK,
                params={"price": outlook.import_now, "later": later_value},
            )

    # 4. Deficit: hold the battery back when a clearly dearer period is coming.
    if (
        inp.net_w < -MIN_POWER_W
        and inp.can_discharge_w > 0
        and outlook.import_now is not None
        and outlook.import_later
        and eta * max(outlook.import_later) - outlook.import_now >= outlook.min_spread
    ):
        return MarketDecision(
            power_w=0.0,
            reason=ReasonCode.HOLD_FOR_EXPENSIVE_HOURS,
            params={"price": outlook.import_now},
        )
    return None

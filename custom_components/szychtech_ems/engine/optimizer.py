"""Rule-based, deterministic energy optimiser.

The optimiser only *recommends*. It turns an ``EnergySnapshot`` into a
``Plan``: a list of ``Recommendation`` objects, each with a reason code and
parameters for a human-readable explanation. It never sends commands; every
plan must pass the independent ``SafetyValidator`` (engine.safety) and only
then may an executor act on it.

Strategies:

* SELF_CONSUMPTION - store PV surplus, cover deficits from the battery.
* COST - charge from the grid when cheap, discharge when expensive, keep
  energy for expensive hours in between (needs price thresholds).
* EV_PRIORITY - PV surplus goes to the EV first; the battery never
  discharges into the EV.
* RESERVE - self-consumption, but never below the outage reserve.
* BALANCED - cost-aware like COST, while keeping the outage reserve.
* MARKET - buys, stores and sells by the market price curve (the Polish RCE),
  see ``market.py``; without current prices it acts like self-consumption.

Missing or stale required data gives a plan without commands and an
``INSUFFICIENT_DATA`` explanation.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from .market import MIN_REFILL_SHARE, PV_FILL_FACTOR, MarketInput, decide
from .models import BatterySpec, EnergySnapshot, GridLimits, InvalidDataError, Quantity
from .prices import PriceOutlook
from .reasons import ReasonCode, explain
from .units import ensure_finite

# Below this the battery stays idle, so it does not flap around zero.
DEADBAND_W: Final = 50.0
# The surplus covers this share of the EV's power: the sun runs the charger.
PV_RUNS_EV_SHARE: Final = 0.9


class Strategy(StrEnum):
    SELF_CONSUMPTION = "self_consumption"
    COST = "cost"
    EV_PRIORITY = "ev_priority"
    RESERVE = "reserve"
    BALANCED = "balanced"
    MARKET = "market"


class ActionKind(StrEnum):
    """What a recommendation is about."""

    BATTERY = "battery"  # power_w: + charge / - discharge, 0 = idle
    EV_LIMIT = "ev_limit"  # power_w: maximum EV charging power
    INFO = "info"  # explanation only, never a command


@dataclass(frozen=True, slots=True, kw_only=True)
class Recommendation:
    kind: ActionKind
    power_w: float
    reason: ReasonCode
    params: Mapping[str, object] = field(default_factory=dict)

    def explain(self, language: str = "en") -> str:
        return explain(self.reason, self.params, language)

    @property
    def is_command(self) -> bool:
        return self.kind is not ActionKind.INFO


@dataclass(frozen=True, slots=True, kw_only=True)
class Preferences:
    strategy: Strategy = Strategy.SELF_CONSUMPTION
    reserve_soc_pct: float = 30.0
    cheap_price: float | None = None  # per kWh; at or below = cheap
    expensive_price: float | None = None  # per kWh; at or above = expensive
    max_data_age: timedelta = timedelta(minutes=5)
    # Recommend pausing EV charging while energy is dear and cheaper hours are
    # coming (needs market prices; never when PV surplus runs the charger).
    ev_cheap_only: bool = False

    def __post_init__(self) -> None:
        if not 0 <= ensure_finite(self.reserve_soc_pct, "reserve_soc_pct") <= 100:
            raise InvalidDataError("reserve_soc_pct must be within 0-100 %")
        if (
            self.cheap_price is not None
            and self.expensive_price is not None
            and self.cheap_price >= self.expensive_price
        ):
            raise InvalidDataError("cheap_price must be lower than expensive_price")
        if self.max_data_age <= timedelta(0):
            raise InvalidDataError("max_data_age must be positive")


@dataclass(frozen=True, slots=True, kw_only=True)
class Forecast:
    """Expected energy for the rest of the day, in Wh (None = unknown)."""

    pv_remaining_wh: float | None = None
    load_remaining_wh: float | None = None
    pv_tomorrow_wh: float | None = None
    # Energy the house will lack in the coming dear hours (needs a consumption
    # forecast); the cost rules then buy only until the battery holds it.
    dear_deficit_wh: float | None = None

    @property
    def pv_ahead_wh(self) -> float | None:
        """PV energy still expected today plus tomorrow (what is known)."""
        known = [
            value
            for value in (self.pv_remaining_wh, self.pv_tomorrow_wh)
            if value is not None
        ]
        return sum(known) if known else None

    @property
    def expected_surplus_wh(self) -> float | None:
        if self.pv_remaining_wh is None or self.load_remaining_wh is None:
            return None
        return self.pv_remaining_wh - self.load_remaining_wh


@dataclass(frozen=True, slots=True, kw_only=True)
class Plan:
    created_at: datetime
    strategy: Strategy
    recommendations: tuple[Recommendation, ...]
    data_ok: bool

    def _power(self, kind: ActionKind) -> float | None:
        for rec in self.recommendations:
            if rec.kind is kind:
                return rec.power_w
        return None

    @property
    def battery_setpoint_w(self) -> float | None:
        return self._power(ActionKind.BATTERY)

    @property
    def ev_limit_w(self) -> float | None:
        return self._power(ActionKind.EV_LIMIT)

    @property
    def primary(self) -> Recommendation | None:
        return self.recommendations[0] if self.recommendations else None


@dataclass(slots=True)
class _State:
    """Fresh input values used by the rules (internal)."""

    pv: float
    load: float
    ev: float
    soc: float | None
    import_price: float | None


class Optimizer:
    """Builds plans for one installation. Stateless between calls."""

    def __init__(
        self,
        *,
        battery: BatterySpec | None,
        grid: GridLimits,
        preferences: Preferences,
    ) -> None:
        self.battery = battery
        self.grid = grid
        self.prefs = preferences

    # --- inputs ---------------------------------------------------------------

    def required_quantities(self) -> frozenset[Quantity]:
        required = {Quantity.PV_POWER, Quantity.LOAD_POWER}
        if self.battery is not None:
            required.add(Quantity.BATTERY_SOC)
        if self.prefs.strategy in (Strategy.COST, Strategy.BALANCED) and (
            self.prefs.cheap_price is not None or self.prefs.expensive_price is not None
        ):
            required.add(Quantity.IMPORT_PRICE)
        return frozenset(required)

    def _read(self, snapshot: EnergySnapshot) -> _State | frozenset[Quantity]:
        age = self.prefs.max_data_age
        unusable = frozenset(
            q for q in self.required_quantities() if not snapshot.is_fresh(q, age)
        )
        if unusable:
            return unusable
        return _State(
            pv=snapshot.fresh_value(Quantity.PV_POWER, age) or 0.0,
            load=snapshot.fresh_value(Quantity.LOAD_POWER, age) or 0.0,
            ev=snapshot.fresh_value(Quantity.EV_POWER, age) or 0.0,
            soc=snapshot.fresh_value(Quantity.BATTERY_SOC, age),
            import_price=snapshot.fresh_value(Quantity.IMPORT_PRICE, age),
        )

    # --- battery limits ---------------------------------------------------------

    def floor_soc(self) -> float:
        """The charge below which the chosen strategy does not discharge."""
        assert self.battery is not None
        if self.prefs.strategy in (
            Strategy.RESERVE,
            Strategy.BALANCED,
            Strategy.MARKET,
        ):
            return max(self.battery.min_soc_pct, self.prefs.reserve_soc_pct)
        return self.battery.min_soc_pct

    def _can_charge(self, soc: float) -> float:
        assert self.battery is not None
        return self.battery.max_charge_w if soc < self.battery.max_soc_pct else 0.0

    def _can_discharge(self, soc: float) -> float:
        assert self.battery is not None
        return self.battery.max_discharge_w if soc > self.floor_soc() else 0.0

    # --- rules --------------------------------------------------------------------

    def _self_consumption(
        self, net: float, soc: float, discharge_reason: ReasonCode
    ) -> list[Recommendation]:
        """Store surplus, cover deficit; ``net`` = production - demand."""
        recs: list[Recommendation] = []
        if net > DEADBAND_W:
            charge = min(net, self._can_charge(soc))
            if charge > 0:
                recs.append(_battery(charge, ReasonCode.CHARGE_FROM_PV_SURPLUS))
            if net - charge > DEADBAND_W:
                recs.append(
                    Recommendation(
                        kind=ActionKind.INFO,
                        power_w=net - charge,
                        reason=ReasonCode.EXPORT_PV_SURPLUS,
                        params={"power": net - charge},
                    )
                )
            if charge <= 0:
                recs.insert(0, _battery(0.0, ReasonCode.BATTERY_IDLE_BALANCED))
        elif net < -DEADBAND_W:
            discharge = min(-net, self._can_discharge(soc))
            if discharge > 0:
                recs.append(_battery(-discharge, discharge_reason))
            else:
                recs.append(
                    _battery(
                        0.0,
                        ReasonCode.HOLD_RESERVE,
                        {"reserve": self.floor_soc()},
                    )
                )
        else:
            recs.append(_battery(0.0, ReasonCode.BATTERY_IDLE_BALANCED))
        return recs

    def _sun_will_fill(self, net: float, soc: float, forecast: Forecast | None) -> bool:
        """True when buying cheap energy is pointless: PV fills the battery today.

        With a consumption forecast the expected surplus has to cover the room
        in the battery. With a PV forecast alone this only holds while the sun
        already gives a surplus, so charging at night (for the morning peak,
        before the sun) is never skipped.
        """
        assert self.battery is not None
        if forecast is None:
            return False
        headroom = self.battery.headroom_wh(soc)
        surplus = forecast.expected_surplus_wh
        if surplus is not None:
            return surplus >= headroom
        remaining = forecast.pv_remaining_wh
        if remaining is None or net <= DEADBAND_W:
            return False
        room = max(headroom, MIN_REFILL_SHARE * self.battery.capacity_wh)
        return remaining >= PV_FILL_FACTOR * room

    def _holds_enough(self, soc: float, forecast: Forecast | None) -> bool:
        """True when the battery already holds what the dear hours will need."""
        assert self.battery is not None
        if forecast is None or forecast.dear_deficit_wh is None:
            return False
        above = max(soc - self.floor_soc(), 0.0) / 100 * self.battery.capacity_wh
        return above * self.battery.discharge_efficiency >= forecast.dear_deficit_wh

    def _cost_rules(
        self, state: _State, soc: float, forecast: Forecast | None
    ) -> list[Recommendation] | None:
        """Price-driven decision, or None when prices give no signal."""
        price = state.import_price
        if price is None:
            return None
        cheap, expensive = self.prefs.cheap_price, self.prefs.expensive_price
        net = state.pv - state.load - state.ev

        if cheap is not None and price <= cheap and self._can_charge(soc) > 0:
            assert self.battery is not None
            if not self._sun_will_fill(net, soc, forecast) and not self._holds_enough(
                soc, forecast
            ):
                power = self._can_charge(soc)
                return [
                    _battery(
                        power,
                        ReasonCode.CHARGE_FROM_GRID_CHEAP,
                        {"price": price},
                    )
                ]

        if expensive is not None and price >= expensive:
            return self._self_consumption(net, soc, ReasonCode.DISCHARGE_EXPENSIVE)

        if expensive is not None and net < -DEADBAND_W:
            # Not expensive yet: keep the energy for the expensive hours.
            return [
                _battery(0.0, ReasonCode.HOLD_FOR_EXPENSIVE_HOURS, {"price": price})
            ]
        return None

    def _market_rules(
        self,
        state: _State,
        soc: float,
        outlook: PriceOutlook | None,
        forecast: Forecast | None = None,
    ) -> list[Recommendation]:
        """Price-driven decision of the MARKET strategy (see market.py)."""
        assert self.battery is not None
        net = state.pv - state.load - state.ev
        if outlook is None:
            recs = self._self_consumption(net, soc, ReasonCode.DISCHARGE_TO_COVER_LOAD)
            recs.append(
                Recommendation(
                    kind=ActionKind.INFO,
                    power_w=0.0,
                    reason=ReasonCode.PRICE_DATA_MISSING,
                )
            )
            return recs
        decision = decide(
            MarketInput(
                net_w=net,
                pv_w=state.pv,
                load_w=state.load,
                ev_w=state.ev,
                battery=self.battery,
                can_charge_w=self._can_charge(soc),
                can_discharge_w=self._can_discharge(soc),
                outlook=outlook,
                export_limit_w=self.grid.max_export_w,
                import_limit_w=self.grid.max_import_w,
                headroom_wh=self.battery.headroom_wh(soc),
                pv_ahead_wh=forecast.pv_ahead_wh if forecast is not None else None,
            )
        )
        if decision is not None:
            return [_battery(decision.power_w, decision.reason, decision.params)]
        return self._self_consumption(net, soc, ReasonCode.DISCHARGE_TO_COVER_LOAD)

    def _battery_rules(
        self,
        state: _State,
        forecast: Forecast | None,
        outlook: PriceOutlook | None = None,
    ) -> list[Recommendation]:
        if self.battery is None or state.soc is None:
            return []
        soc = state.soc
        strategy = self.prefs.strategy
        if strategy is Strategy.MARKET:
            return self._market_rules(state, soc, outlook, forecast)
        if strategy in (Strategy.COST, Strategy.BALANCED):
            cost = self._cost_rules(state, soc, forecast)
            if cost is not None:
                return [_with_price(rec, state.import_price) for rec in cost]
        if strategy is Strategy.EV_PRIORITY:
            # The battery serves the house only, never the EV.
            return self._self_consumption(
                state.pv - state.load - _ev_from_surplus(state),
                soc,
                ReasonCode.DISCHARGE_TO_COVER_LOAD,
            )
        return self._self_consumption(
            state.pv - state.load - state.ev,
            soc,
            ReasonCode.DISCHARGE_TO_COVER_LOAD,
        )

    def _ev_rules(
        self,
        state: _State,
        battery_w: float,
        outlook: PriceOutlook | None = None,
    ) -> list[Recommendation]:
        recs: list[Recommendation] = []
        if state.ev <= 0:
            return recs
        if self.prefs.ev_cheap_only and outlook is not None:
            pause = self._pause_ev(state, outlook)
            if pause is not None:
                recs.append(pause)
        if self.prefs.strategy is Strategy.EV_PRIORITY:
            from_pv = min(state.ev, max(state.pv - state.load, 0.0))
            if from_pv > DEADBAND_W:
                recs.append(
                    Recommendation(
                        kind=ActionKind.INFO,
                        power_w=from_pv,
                        reason=ReasonCode.PV_SURPLUS_TO_EV,
                        params={"power": from_pv},
                    )
                )
        limit = self.grid.max_import_w
        if limit is not None:
            expected_grid = state.load + state.ev + battery_w - state.pv
            if expected_grid > limit:
                allowed = max(state.ev - (expected_grid - limit), 0.0)
                recs.append(
                    Recommendation(
                        kind=ActionKind.EV_LIMIT,
                        power_w=allowed,
                        reason=ReasonCode.LIMIT_EV_GRID,
                        params={"power": allowed, "limit": limit},
                    )
                )
        return recs

    def _pause_ev(self, state: _State, outlook: PriceOutlook) -> Recommendation | None:
        """Pause EV charging while energy is dear and cheaper hours are coming."""
        now = outlook.import_now
        if now is None or not outlook.import_later:
            return None
        if state.pv - state.load >= PV_RUNS_EV_SHARE * state.ev:
            return None  # the sun runs the charger: it is free
        cheaper = min(outlook.import_later)
        if outlook.import_is_cheap or cheaper + outlook.min_spread > now:
            return None  # cheap already, or nothing clearly cheaper ahead
        return Recommendation(
            kind=ActionKind.EV_LIMIT,
            power_w=0.0,
            reason=ReasonCode.PAUSE_EV_EXPENSIVE,
            params={"price": now, "cheaper": cheaper},
        )

    # --- public API ------------------------------------------------------------

    def plan(
        self,
        snapshot: EnergySnapshot,
        forecast: Forecast | None = None,
        outlook: PriceOutlook | None = None,
    ) -> Plan:
        state = self._read(snapshot)
        if isinstance(state, frozenset):
            missing = ", ".join(sorted(q.value for q in state))
            return Plan(
                created_at=snapshot.taken_at,
                strategy=self.prefs.strategy,
                recommendations=(
                    Recommendation(
                        kind=ActionKind.INFO,
                        power_w=0.0,
                        reason=ReasonCode.INSUFFICIENT_DATA,
                        params={"quantities": missing},
                    ),
                ),
                data_ok=False,
            )

        recs = self._battery_rules(state, forecast, outlook)
        battery_w = next((r.power_w for r in recs if r.kind is ActionKind.BATTERY), 0.0)
        recs.extend(self._ev_rules(state, battery_w, outlook))
        return Plan(
            created_at=snapshot.taken_at,
            strategy=self.prefs.strategy,
            recommendations=tuple(recs),
            data_ok=True,
        )


def _battery(
    power_w: float, reason: ReasonCode, params: Mapping[str, object] | None = None
) -> Recommendation:
    return Recommendation(
        kind=ActionKind.BATTERY,
        power_w=power_w,
        reason=reason,
        params={"power": abs(power_w), **(params or {})},
    )


def _with_price(rec: Recommendation, price: float | None) -> Recommendation:
    if "price" in rec.params or price is None:
        return rec
    return Recommendation(
        kind=rec.kind,
        power_w=rec.power_w,
        reason=rec.reason,
        params={**rec.params, "price": price},
    )


def _ev_from_surplus(state: _State) -> float:
    """EV power that PV surplus covers in EV_PRIORITY (house first)."""
    return min(state.ev, max(state.pv - state.load, 0.0))

"""Tests for the MARKET strategy (engine.market and its use in the optimiser)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.market import MIN_POWER_W, MarketDecision, MarketInput, decide
from engine.models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    Quantity,
    Reading,
)
from engine.optimizer import (
    ActionKind,
    Forecast,
    Optimizer,
    Preferences,
    Strategy,
)
from engine.prices import PriceOutlook
from engine.reasons import ReasonCode
from engine.safety import SafetyValidator, Verdict

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
BATTERY = BatterySpec(
    capacity_wh=10000, max_charge_w=5000, max_discharge_w=4000, min_soc_pct=10
)


def outlook(
    *,
    export_now: float = 0.4,
    raw: float | None = None,
    import_now: float | None = 1.0,
    export_later: tuple[float, ...] = (),
    import_later: tuple[float, ...] = (1.0, 1.0, 1.0, 1.0),
    spread: float = 0.15,
    cycle_cost: float = 0.0,
) -> PriceOutlook:
    return PriceOutlook(
        at=NOW,
        export_now=export_now,
        export_raw_mwh=export_now * 1000 if raw is None else raw,
        import_now=import_now,
        export_later=export_later,
        import_later=import_later,
        min_spread=spread,
        cycle_cost=cycle_cost,
    )


def market(
    prices: PriceOutlook,
    *,
    pv: float = 3000,
    load: float = 1000,
    ev: float = 0,
    charge: float = 5000,
    discharge: float = 4000,
    export_limit: float | None = None,
    import_limit: float | None = None,
    headroom_wh: float = 5000,
    pv_ahead_wh: float | None = None,
) -> MarketDecision | None:
    return decide(
        MarketInput(
            net_w=pv - load - ev,
            pv_w=pv,
            load_w=load,
            ev_w=ev,
            battery=BATTERY,
            can_charge_w=charge,
            can_discharge_w=discharge,
            outlook=prices,
            export_limit_w=export_limit,
            import_limit_w=import_limit,
            headroom_wh=headroom_wh,
            pv_ahead_wh=pv_ahead_wh,
        )
    )


# --- PV surplus: store or sell ------------------------------------------------


def test_surplus_is_stored_when_it_is_worth_more_later() -> None:
    # Selling now pays 0.40, the stored kWh avoids a 1.00 purchase later.
    decision = market(outlook(export_now=0.4, export_later=(0.6,)))
    assert decision is not None
    assert decision.reason is ReasonCode.STORE_FOR_LATER
    assert decision.power_w == 2000  # the whole surplus, below the charge limit
    assert decision.params["later"] == pytest.approx(0.9025)


def test_surplus_is_sold_when_storing_gains_too_little() -> None:
    cheap_later = (0.5, 0.5, 0.5)
    decision = market(
        outlook(
            export_now=0.4,
            import_now=0.5,
            import_later=cheap_later,
            export_later=(0.3,),
        )
    )
    assert decision is not None
    assert decision.reason is ReasonCode.SELL_PV_NOW
    assert decision.power_w == 0.0


def test_a_zero_or_negative_price_always_means_store() -> None:
    decision = market(outlook(export_now=0.0, raw=-120))
    assert decision is not None
    assert decision.reason is ReasonCode.CHARGE_AVOID_EXPORT
    assert decision.power_w == 2000
    assert decision.params["price"] == pytest.approx(-0.12)


def test_a_negative_price_with_a_full_battery_warns_about_exporting() -> None:
    decision = market(outlook(export_now=0.0, raw=-120), charge=0)
    assert decision is not None
    assert decision.reason is ReasonCode.EXPORT_AT_NEGATIVE_PRICE
    assert decision.power_w == 0.0
    # A price of exactly zero with a full battery gives no opinion.
    assert market(outlook(export_now=0.0, raw=0.0), charge=0) is None


def test_a_full_battery_has_no_market_opinion_on_a_surplus() -> None:
    assert market(outlook(export_later=(0.6,)), charge=0) is None


# --- selling from the battery ---------------------------------------------------------


def peak_prices(**overrides: object) -> PriceOutlook:
    values: dict[str, object] = {
        "export_now": 2.0,
        "export_later": (1.2, 1.0),
        "import_now": 1.0,
        "import_later": (1.0, 1.0),
    }
    values.update(overrides)
    return outlook(**values)  # type: ignore[arg-type]


def test_the_battery_sells_at_the_peak_when_refilling_is_cheap() -> None:
    decision = market(peak_prices(), pv=0, load=500)
    assert decision is not None
    assert decision.reason is ReasonCode.SELL_FROM_BATTERY_PEAK
    assert decision.power_w == -4000  # the full discharge power
    assert decision.params["peak"] == pytest.approx(2.0)
    assert decision.params["refill"] == pytest.approx(1.0 / 0.9025)


def test_selling_respects_the_export_limit() -> None:
    decision = market(peak_prices(), pv=0, load=500, export_limit=3000)
    assert decision is not None
    assert decision.power_w == pytest.approx(-3500)  # 3000 export + 500 house


def test_no_selling_when_pv_already_fills_the_export_limit() -> None:
    decision = market(peak_prices(), pv=5000, load=500, export_limit=3000)
    assert decision is None or decision.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK


def test_no_selling_below_the_reserve_or_off_the_peak() -> None:
    no_discharge = market(peak_prices(), pv=0, load=500, discharge=0)
    assert no_discharge is None or no_discharge.power_w >= 0
    off_peak = market(peak_prices(export_later=(3.0,)), pv=0, load=500)
    assert off_peak is None or off_peak.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK


def test_no_selling_when_the_spread_is_too_small() -> None:
    thin = peak_prices(export_now=1.2, export_later=(1.1,))
    decision = market(thin, pv=0, load=500)
    assert decision is None or decision.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK


# --- charging from the grid -----------------------------------------------------------


def test_grid_charging_when_cheap_now_and_dear_later() -> None:
    prices = outlook(
        import_now=0.5,
        import_later=(1.0, 1.2, 0.9),
        export_later=(1.0,),
        export_now=0.1,
    )
    decision = market(prices, pv=0, load=500)
    assert decision is not None
    assert decision.reason is ReasonCode.CHARGE_FROM_GRID_FOR_PEAK
    assert decision.power_w == 5000  # the charge limit
    assert decision.params["price"] == pytest.approx(0.5)


def test_grid_charging_respects_the_import_limit() -> None:
    prices = outlook(
        import_now=0.5, import_later=(1.0, 1.2), export_later=(), export_now=0.1
    )
    decision = market(prices, pv=0, load=500, import_limit=3000)
    assert decision is not None
    assert decision.power_w == pytest.approx(2500)  # 3000 limit minus the house


def test_no_grid_charging_when_now_is_not_among_the_cheap_hours() -> None:
    prices = outlook(import_now=0.5, import_later=(0.3, 0.4, 0.45, 0.6), export_now=0.1)
    assert market(prices, pv=0, load=500) is None


def test_no_grid_charging_with_a_fixed_tariff_and_no_better_price_later() -> None:
    assert market(outlook(import_now=1.0, export_now=0.3), pv=0, load=500) is None


# --- holding back in a deficit --------------------------------------------------------


def test_the_battery_is_held_back_before_a_dearer_period() -> None:
    prices = outlook(
        import_now=0.5, import_later=(0.6, 1.0, 0.9), export_now=0.1, export_later=()
    )
    decision = market(prices, pv=0, load=800, charge=0)
    assert decision is not None
    assert decision.reason is ReasonCode.HOLD_FOR_EXPENSIVE_HOURS
    assert decision.power_w == 0.0


def test_no_hold_with_a_fixed_tariff() -> None:
    assert market(outlook(import_now=1.0), pv=0, load=800, charge=0) is None


# --- properties ---------------------------------------------------------------


@given(
    pv=st.floats(0, 10000),
    load=st.floats(0, 10000),
    ev=st.floats(0, 8000),
    charge=st.sampled_from([0.0, 1000.0, 5000.0]),
    discharge=st.sampled_from([0.0, 2000.0, 4000.0]),
    export_now=st.floats(0, 3),
    raw=st.one_of(st.none(), st.floats(-500, 3000)),
    import_now=st.one_of(st.none(), st.floats(-0.2, 3)),
    later=st.lists(st.floats(0, 3), max_size=6),
    export_limit=st.one_of(st.none(), st.floats(0, 8000)),
    import_limit=st.one_of(st.none(), st.floats(1000, 20000)),
)
def test_a_decision_never_exceeds_what_the_battery_can_do(
    pv: float,
    load: float,
    ev: float,
    charge: float,
    discharge: float,
    export_now: float,
    raw: float | None,
    import_now: float | None,
    later: list[float],
    export_limit: float | None,
    import_limit: float | None,
) -> None:
    prices = outlook(
        export_now=export_now,
        raw=raw,
        import_now=import_now,
        export_later=tuple(later),
        import_later=tuple(later),
    )
    decision = market(
        prices,
        pv=pv,
        load=load,
        ev=ev,
        charge=charge,
        discharge=discharge,
        export_limit=export_limit,
        import_limit=import_limit,
    )
    if decision is None:
        return
    assert decision.power_w <= charge + 1e-6
    assert -decision.power_w <= discharge + 1e-6
    if decision.power_w > 0:
        assert decision.power_w >= MIN_POWER_W
        if import_limit is not None and decision.reason is (
            ReasonCode.CHARGE_FROM_GRID_FOR_PEAK
        ):
            assert load + ev + decision.power_w - pv <= import_limit + 1e-6
    if decision.power_w < 0:
        assert -decision.power_w >= MIN_POWER_W
        if export_limit is not None:
            assert pv - load - ev - decision.power_w <= export_limit + 1e-6


# --- the strategy in the optimiser --------------------------------------------


def snapshot(*, pv: float, load: float, soc: float) -> EnergySnapshot:
    def r(value: float) -> Reading:
        return Reading(value=value, measured_at=NOW, source="test")

    return EnergySnapshot(
        taken_at=NOW,
        readings={
            Quantity.PV_POWER: r(pv),
            Quantity.LOAD_POWER: r(load),
            Quantity.EV_POWER: r(0),
            Quantity.BATTERY_SOC: r(soc),
        },
    )


def optimizer(grid: GridLimits | None = None, reserve: float = 30.0) -> Optimizer:
    return Optimizer(
        battery=BATTERY,
        grid=grid or GridLimits(),
        preferences=Preferences(strategy=Strategy.MARKET, reserve_soc_pct=reserve),
    )


def test_without_prices_the_market_strategy_acts_like_self_consumption() -> None:
    plan = optimizer().plan(snapshot(pv=3000, load=1000, soc=50))
    assert plan.data_ok
    assert plan.primary is not None
    assert plan.primary.reason is ReasonCode.CHARGE_FROM_PV_SURPLUS
    reasons = [r.reason for r in plan.recommendations]
    assert ReasonCode.PRICE_DATA_MISSING in reasons
    info = next(r for r in plan.recommendations if r.kind is ActionKind.INFO)
    assert not info.is_command


def test_with_prices_the_plan_follows_them_and_explains_in_both_languages() -> None:
    plan = optimizer().plan(snapshot(pv=0, load=500, soc=80), outlook=peak_prices())
    assert plan.primary is not None
    assert plan.primary.reason is ReasonCode.SELL_FROM_BATTERY_PEAK
    assert plan.battery_setpoint_w == -4000
    assert "2.00" in plan.primary.explain("en")
    assert "Sprzedaż" in plan.primary.explain("pl")


def test_the_market_strategy_keeps_the_outage_reserve() -> None:
    plan = optimizer(reserve=30).plan(
        snapshot(pv=0, load=500, soc=30), outlook=peak_prices()
    )
    assert plan.primary is not None
    assert plan.primary.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK
    assert (plan.battery_setpoint_w or 0.0) >= 0.0


def test_market_plans_still_pass_through_the_safety_validator() -> None:
    export_limit = 1000.0
    grid = GridLimits(max_export_w=export_limit)
    snap = snapshot(pv=0, load=500, soc=80)
    plan = optimizer(grid).plan(snap, outlook=peak_prices())
    report = SafetyValidator(battery=BATTERY, grid=grid).validate(plan, snap)
    action = report.actions[0]
    assert action.verdict in (Verdict.APPROVED, Verdict.CLAMPED)
    assert action.approved_power_w is not None
    assert -action.approved_power_w <= export_limit + 500 + 1e-6


# --- cycle cost, PV forecast and EV charging by price ------------------------


def test_the_cycle_cost_stops_a_marginal_storing() -> None:
    marginal = outlook(export_now=0.4, export_later=(0.6,), cycle_cost=0.0)
    assert market(marginal).reason is ReasonCode.STORE_FOR_LATER  # type: ignore[union-attr]
    worn = outlook(export_now=0.4, export_later=(0.6,), cycle_cost=0.45)
    decision = market(worn)
    assert decision is not None
    assert decision.reason is ReasonCode.SELL_PV_NOW  # a 0.50 gain < 0.15 + 0.45


def test_the_cycle_cost_stops_a_marginal_sale_from_the_battery() -> None:
    prices = peak_prices(export_now=1.5, export_later=(1.2,))
    assert market(prices, pv=0, load=500) is not None  # 1.5 - 1.11 > 0.15
    thin = peak_prices(export_now=1.5, export_later=(1.2,), cycle_cost=0.4)
    decision = market(thin, pv=0, load=500)
    assert decision is None or decision.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK


def test_pv_that_will_refill_the_battery_makes_a_sale_attractive() -> None:
    prices = peak_prices(export_now=1.2, export_later=(0.3,))
    plain = market(prices, pv=0, load=500)
    assert plain is None or plain.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK
    # 100 kWh of PV ahead against a 10 kWh battery: the refill is free.
    sunny = market(prices, pv=0, load=500, pv_ahead_wh=100_000)
    assert sunny is not None
    assert sunny.reason is ReasonCode.SELL_FROM_BATTERY_PEAK
    assert sunny.params["refill"] == pytest.approx(0.3 / 0.9025)


def test_a_small_forecast_does_not_count_as_a_free_refill() -> None:
    prices = peak_prices(export_now=1.2, export_later=(0.3,))
    cloudy = market(prices, pv=0, load=500, pv_ahead_wh=3_000)
    assert cloudy is None or cloudy.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK


def test_no_grid_charging_when_the_sun_will_do_it_for_free() -> None:
    prices = outlook(
        import_now=0.5,
        import_later=(1.0, 1.2, 0.9),
        export_later=(1.0,),
        export_now=0.1,
    )
    assert (
        market(prices, pv=0, load=500).reason  # type: ignore[union-attr]
        is ReasonCode.CHARGE_FROM_GRID_FOR_PEAK
    )
    sunny = market(prices, pv=0, load=500, pv_ahead_wh=100_000)
    assert sunny is None or sunny.reason is not ReasonCode.CHARGE_FROM_GRID_FOR_PEAK


def test_the_optimiser_hands_the_forecast_to_the_market_rules() -> None:
    forecast = Forecast(pv_remaining_wh=20_000, pv_tomorrow_wh=60_000)
    assert forecast.pv_ahead_wh == 80_000
    prices = peak_prices(export_now=1.2, export_later=(0.3,))
    snap = snapshot(pv=0, load=500, soc=80)
    plain = optimizer().plan(snap, outlook=prices)
    sunny = optimizer().plan(snap, forecast=forecast, outlook=prices)
    assert plain.primary is not None
    assert plain.primary.reason is not ReasonCode.SELL_FROM_BATTERY_PEAK
    assert sunny.primary is not None
    assert sunny.primary.reason is ReasonCode.SELL_FROM_BATTERY_PEAK


def ev_snapshot(*, pv: float, load: float, ev: float) -> EnergySnapshot:
    def r(value: float) -> Reading:
        return Reading(value=value, measured_at=NOW, source="test")

    return EnergySnapshot(
        taken_at=NOW,
        readings={
            Quantity.PV_POWER: r(pv),
            Quantity.LOAD_POWER: r(load),
            Quantity.EV_POWER: r(ev),
            Quantity.BATTERY_SOC: r(50),
        },
    )


def ev_optimizer(*, cheap_only: bool) -> Optimizer:
    return Optimizer(
        battery=BATTERY,
        grid=GridLimits(),
        preferences=Preferences(strategy=Strategy.MARKET, ev_cheap_only=cheap_only),
    )


def ev_prices(**overrides: object) -> PriceOutlook:
    values: dict[str, object] = {
        "export_now": 0.3,
        "import_now": 1.0,
        "import_later": (0.5, 0.4, 0.45, 0.9),
    }
    values.update(overrides)
    return outlook(**values)  # type: ignore[arg-type]


def ev_limit(plan: object) -> object:
    return next(
        (r for r in plan.recommendations if r.kind is ActionKind.EV_LIMIT),  # type: ignore[attr-defined]
        None,
    )


def test_ev_charging_is_paused_while_energy_is_dear_and_cheaper_is_coming() -> None:
    plan = ev_optimizer(cheap_only=True).plan(
        ev_snapshot(pv=0, load=500, ev=7000), outlook=ev_prices()
    )
    rec = ev_limit(plan)
    assert rec is not None
    assert rec.reason is ReasonCode.PAUSE_EV_EXPENSIVE  # type: ignore[attr-defined]
    assert rec.power_w == 0.0  # type: ignore[attr-defined]
    assert "Pausing EV charging" in rec.explain("en")  # type: ignore[attr-defined]


def test_ev_charging_is_left_alone_by_default() -> None:
    plan = ev_optimizer(cheap_only=False).plan(
        ev_snapshot(pv=0, load=500, ev=7000), outlook=ev_prices()
    )
    assert ev_limit(plan) is None


def test_the_sun_running_the_charger_is_never_paused() -> None:
    plan = ev_optimizer(cheap_only=True).plan(
        ev_snapshot(pv=8000, load=500, ev=7000), outlook=ev_prices()
    )
    assert ev_limit(plan) is None


def test_ev_charging_continues_when_it_is_cheap_or_nothing_cheaper_is_ahead() -> None:
    optimizer_on = ev_optimizer(cheap_only=True)
    cheap_now = ev_prices(import_now=0.3, import_later=(0.5, 0.9, 1.0, 0.8))
    assert (
        ev_limit(
            optimizer_on.plan(ev_snapshot(pv=0, load=500, ev=7000), outlook=cheap_now)
        )
        is None
    )
    nothing_better = ev_prices(import_now=1.0, import_later=(1.0, 0.95, 1.0))
    assert (
        ev_limit(
            optimizer_on.plan(
                ev_snapshot(pv=0, load=500, ev=7000), outlook=nothing_better
            )
        )
        is None
    )
    # No prices at all: no pausing on a guess.
    assert ev_limit(optimizer_on.plan(ev_snapshot(pv=0, load=500, ev=7000))) is None
    # And an idle charger has nothing to pause.
    assert (
        ev_limit(
            optimizer_on.plan(ev_snapshot(pv=0, load=500, ev=0), outlook=ev_prices())
        )
        is None
    )

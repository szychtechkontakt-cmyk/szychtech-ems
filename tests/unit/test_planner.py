"""Tests for the plan ahead (engine.planner) and the consumption profile."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engine.load_profile import build_profile
from engine.models import BatterySpec, GridLimits
from engine.optimizer import Preferences, Strategy
from engine.planner import (
    Device,
    HourInput,
    best_strategy,
    best_window,
    compare_strategies,
    cost_without_battery,
    dear_deficit_wh,
    simulate_day,
)

MIDNIGHT = datetime(2026, 6, 22, tzinfo=UTC)  # a Monday
BATTERY = BatterySpec(
    capacity_wh=10000,
    max_charge_w=5000,
    max_discharge_w=5000,
    min_soc_pct=10,
    max_soc_pct=95,
)


def hours(
    count: int = 24,
    *,
    load: float = 500,
    pv_at_noon: float = 4000,
    start: datetime = MIDNIGHT,
) -> list[HourInput]:
    """Cheap nights (22-6), dear days; PV between 8 and 16."""
    result = []
    for index in range(count):
        when = start + timedelta(hours=index)
        cheap = when.hour >= 22 or when.hour < 6
        result.append(
            HourInput(
                start=when,
                pv_w=pv_at_noon if 8 <= when.hour < 16 else 0.0,
                load_w=load,
                ev_w=0.0,
                import_price=0.4 if cheap else 1.3,
                export_price=0.3,
            )
        )
    return result


def prefs(strategy: Strategy = Strategy.SELF_CONSUMPTION) -> Preferences:
    return Preferences(
        strategy=strategy, cheap_price=0.5, expensive_price=1.2, reserve_soc_pct=40
    )


def run(strategy: Strategy, soc: float = 50, **kwargs: float):  # type: ignore[no-untyped-def]
    return simulate_day(
        hours(),
        preferences=prefs(strategy),
        battery=BATTERY,
        grid=GridLimits(),
        soc_pct=soc,
        **kwargs,  # type: ignore[arg-type]
    )


def test_plan_covers_every_hour_and_stays_within_the_battery() -> None:
    plan = run(Strategy.SELF_CONSUMPTION)
    assert [s.start for s in plan.steps] == [h.start for h in hours()]
    assert all(10 - 1e-6 <= s.soc_pct <= 95 + 1e-6 for s in plan.steps)
    for step in plan.steps:  # energy balance of every hour
        assert step.grid_w == pytest.approx(
            step.load_w + step.ev_w + step.battery_w - step.pv_w
        )


@pytest.mark.parametrize(
    "strategy", [Strategy.RESERVE, Strategy.BALANCED, Strategy.MARKET]
)
def test_a_whole_hour_never_digs_into_the_reserve(strategy: Strategy) -> None:
    plan = run(strategy, soc=42)
    assert min(s.soc_pct for s in plan.steps) >= 40 - 1e-6


def test_wear_and_stored_energy_enter_the_result() -> None:
    plan = run(Strategy.SELF_CONSUMPTION, wear_per_kwh=0.1)
    assert plan.wear_cost > 0
    assert plan.result == pytest.approx(
        plan.energy_cost + plan.wear_cost - plan.stored_value
    )


def test_every_strategy_is_compared_and_the_cheapest_named() -> None:
    plans = compare_strategies(
        hours(pv_at_noon=0),
        preferences=prefs(),
        battery=BATTERY,
        grid=GridLimits(),
        soc_pct=20,
    )
    assert set(plans) == set(Strategy)
    best = best_strategy(plans, Strategy.SELF_CONSUMPTION)
    assert plans[best].result == min(p.result for p in plans.values())
    # Without sun, buying at night for the dear day has to pay off.
    assert plans[Strategy.COST].result < plans[Strategy.SELF_CONSUMPTION].result


def test_the_current_strategy_wins_a_tie() -> None:
    plans = compare_strategies(
        hours(),
        preferences=prefs(),
        battery=BATTERY,
        grid=GridLimits(),
        soc_pct=50,
    )
    assert plans[Strategy.RESERVE].result >= plans[Strategy.SELF_CONSUMPTION].result - 5
    same = dict.fromkeys(Strategy, plans[Strategy.SELF_CONSUMPTION])
    assert best_strategy(same, Strategy.EV_PRIORITY) is Strategy.EV_PRIORITY


def test_cost_without_battery_buys_and_sells_the_difference() -> None:
    two = [
        HourInput(
            start=MIDNIGHT,
            pv_w=0,
            load_w=1000,
            ev_w=0,
            import_price=1.0,
            export_price=0.5,
        ),
        HourInput(
            start=MIDNIGHT + timedelta(hours=1),
            pv_w=3000,
            load_w=1000,
            ev_w=0,
            import_price=1.0,
            export_price=0.5,
        ),
    ]
    assert cost_without_battery(two) == pytest.approx(1.0 - 1.0)


def test_a_small_surplus_does_not_hide_a_dear_evening() -> None:
    cloudy = hours(pv_at_noon=600)[2:]  # only 100 W over the load by day
    # 06-08 and 16-22 lack 500 W each; eight hours bring back just 800 Wh.
    assert dear_deficit_wh(cloudy, 1.2) == pytest.approx(1000 + 3000 - 800)


def test_dear_deficit_counts_what_the_sun_does_not_bring() -> None:
    # From 02:00: dear 06:00-08:00 lack the load, the sun then covers the rest.
    assert dear_deficit_wh(hours()[2:], 1.2) == pytest.approx(1000)
    assert dear_deficit_wh(hours(), None) is None
    assert dear_deficit_wh(hours(), 5.0) is None  # nothing known to be dear
    # Dear hours only after a sunny day: the sun serves them, not the night.
    evening = [
        replace(h, import_price=1.3 if 17 <= h.start.hour < 21 else 0.4)
        for h in hours(48)[2:]
    ]
    assert dear_deficit_wh(evening, 1.2) == 0


def test_cost_rules_stop_buying_once_the_battery_holds_enough() -> None:
    full_enough = run(Strategy.COST, soc=60)
    night = full_enough.steps[:6]
    assert all(s.battery_w <= 0 for s in night)  # 4.7 kWh cover the 1 kWh
    blind = simulate_day(
        hours(),
        preferences=prefs(Strategy.COST),
        battery=BATTERY,
        grid=GridLimits(),
        soc_pct=60,
        know_load=False,
    )
    assert blind.steps[0].battery_w > 0  # without a load forecast: buy


def test_best_window_prefers_surplus_sun_and_cheap_nights() -> None:
    sunny = best_window(hours()[6:], Device(key="x", power_w=2000, hours=3))
    assert sunny is not None
    assert sunny.start.hour == 8
    assert sunny.end - sunny.start == timedelta(hours=3)
    assert sunny.saving > 0
    two_days = hours(48, pv_at_noon=0)
    dark = best_window(two_days[12:], Device(key="x", power_w=2000, hours=3))
    assert dark is not None
    assert dark.start.hour == 22
    assert best_window(hours(2), Device(key="x", power_w=1000, hours=3)) is None


@settings(max_examples=30, deadline=None)
@given(
    strategy=st.sampled_from(list(Strategy)),
    soc=st.floats(min_value=0, max_value=100),
    load=st.floats(min_value=0, max_value=6000),
    pv=st.floats(min_value=0, max_value=9000),
)
def test_any_day_can_be_planned(
    strategy: Strategy, soc: float, load: float, pv: float
) -> None:
    plan = simulate_day(
        hours(load=load, pv_at_noon=pv),
        preferences=prefs(strategy),
        battery=BATTERY,
        grid=GridLimits(max_import_w=10000, max_export_w=5000),
        soc_pct=soc,
    )
    assert len(plan.steps) == 24
    low = min(soc, 10)
    high = max(soc, 95)
    assert all(low - 1e-6 <= s.soc_pct <= high + 1e-6 for s in plan.steps)


# --- consumption profile ------------------------------------------------------------


def samples(days: int, watts: float = 700) -> list[tuple[datetime, float]]:
    return [
        (MIDNIGHT + timedelta(days=day, hours=hour), watts + hour)
        for day in range(days)
        for hour in range(24)
    ]


def test_profile_needs_a_few_days() -> None:
    assert build_profile(samples(2)).power_w(MIDNIGHT) is None
    profile = build_profile(samples(3))
    assert profile.days == 3
    assert profile.power_w(MIDNIGHT + timedelta(hours=7)) == pytest.approx(707)


def test_profile_separates_weekends_and_drops_nonsense() -> None:
    data = samples(5)  # Monday to Friday
    saturday = MIDNIGHT + timedelta(days=5)
    data += [(saturday + timedelta(weeks=w), 2000.0) for w in range(2)]
    data += [(MIDNIGHT, -5.0), (MIDNIGHT, float("nan"))]
    profile = build_profile(data)
    assert profile.power_w(saturday) == pytest.approx(2000)
    assert profile.power_w(MIDNIGHT) == pytest.approx(700)

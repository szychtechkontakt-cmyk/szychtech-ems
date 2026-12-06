"""Tests for market prices (engine.prices): RCE parsing, curve, price model."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.prices import (
    BuyMode,
    PriceCurve,
    PriceDataError,
    PriceModel,
    PricePoint,
    TariffMode,
    build_outlook,
    extreme_hours,
    in_hours,
    parse_hours,
    parse_rce,
    rce_query_url,
)

# Rows exactly as the PSE API returned them (winter, local time UTC+1).
REAL_ROWS: list[dict[str, object]] = [
    {
        "dtime": "2026-12-06 00:15:00",
        "period": "00:00 - 00:15",
        "rce_pln": 1023.76,
        "dtime_utc": "2026-12-05 23:15:00",
        "business_date": "2026-12-06",
    },
    {
        "dtime": "2026-12-06 00:30:00",
        "rce_pln": "814.07000",
        "dtime_utc": "2026-12-05 23:30:00",
        "business_date": "2026-12-06",
    },
    {
        "dtime": "2026-12-06 00:45:00",
        "rce_pln": 685.38,
        "dtime_utc": "2026-12-05 23:45:00",
        "business_date": "2026-12-06",
    },
    {
        "dtime": "2026-12-06 01:00:00",
        "rce_pln": 582.52,
        "dtime_utc": "2026-12-06 00:00:00",
        "business_date": "2026-12-06",
    },
]
T0 = datetime(2026, 12, 5, 23, 0, tzinfo=UTC)  # start of the first quarter


def curve_of(prices: Sequence[float], start: datetime = T0) -> PriceCurve:
    points = [
        PricePoint(start + i * timedelta(minutes=15), price)
        for i, price in enumerate(prices)
    ]
    return PriceCurve(points, fetched_at=start)


# --- parsing -----------------------------------------------------------------


def test_the_row_time_is_the_end_of_the_quarter() -> None:
    points = parse_rce(REAL_ROWS)
    assert [p.start for p in points] == [
        T0 + i * timedelta(minutes=15) for i in range(4)
    ]
    assert points[0].pln_per_mwh == pytest.approx(1023.76)
    assert points[1].pln_per_mwh == pytest.approx(814.07)  # a numeric string
    assert points[0].end == T0 + timedelta(minutes=15)


def test_bad_rows_are_skipped_and_nothing_usable_is_refused() -> None:
    rows: list[dict[str, object]] = [
        *REAL_ROWS[:1],
        {"dtime_utc": "yesterday", "rce_pln": 1},
        {"dtime_utc": "2026-12-06 01:15:00"},
        {"dtime_utc": "2026-12-06 01:30:00", "rce_pln": "abc"},
        {"dtime_utc": "2026-12-06 01:45:00", "rce_pln": float("nan")},
        {"dtime_utc": "2026-12-06 02:00:00", "rce_pln": 10**9},
        {"dtime_utc": "2026-12-06 02:15:00", "rce_pln": None},
    ]
    assert len(parse_rce(rows)) == 1
    with pytest.raises(PriceDataError):
        parse_rce(rows[1:])
    with pytest.raises(PriceDataError):
        parse_rce([])


def test_duplicate_quarters_keep_the_last_row_and_negative_prices_are_valid() -> None:
    rows: list[dict[str, object]] = [
        {"dtime_utc": "2026-12-06 12:00:00", "rce_pln": 100},
        {"dtime_utc": "2026-12-06 12:00:00", "rce_pln": -35.5},
    ]
    points = parse_rce(rows)
    assert len(points) == 1
    assert points[0].pln_per_mwh == pytest.approx(-35.5)


@given(
    st.lists(
        st.dictionaries(
            st.sampled_from(["dtime_utc", "rce_pln", "x"]),
            st.one_of(st.text(max_size=12), st.floats(), st.integers(), st.none()),
            max_size=3,
        ),
        max_size=6,
    )
)
def test_parsing_garbage_only_ever_raises_the_price_error(
    rows: list[dict[str, object]],
) -> None:
    try:
        points = parse_rce(rows)
    except PriceDataError:
        return
    assert points
    assert all(p.start.tzinfo is not None for p in points)


def test_query_url_filters_by_business_date_and_is_encoded() -> None:
    url = rce_query_url(date(2026, 12, 6), date(2026, 12, 7))
    assert url.startswith("https://api.raporty.pse.pl/api/rce-pln?$filter=")
    assert "business_date%20ge%20%272026-12-06%27" in url
    assert "business_date%20le%20%272026-12-07%27" in url
    assert url.endswith("&$orderby=dtime_utc")
    assert " " not in url


# --- curve -------------------------------------------------------------------


def test_curve_looks_prices_up_by_moment() -> None:
    curve = curve_of([100, 200, 300, 400])
    assert curve.mwh_at(T0) == 100
    assert curve.mwh_at(T0 + timedelta(minutes=14, seconds=59)) == 100
    assert curve.mwh_at(T0 + timedelta(minutes=15)) == 200
    assert curve.mwh_at(T0 + timedelta(minutes=59)) == 400
    assert curve.mwh_at(T0 - timedelta(seconds=1)) is None
    assert curve.mwh_at(T0 + timedelta(hours=1)) is None  # past the last quarter
    assert curve.covers(T0)
    assert not curve.covers(T0 + timedelta(hours=2))
    assert curve.start == T0
    assert curve.end == T0 + timedelta(hours=1)
    assert len(curve) == 4


def test_a_gap_in_the_data_is_not_filled() -> None:
    points = [PricePoint(T0, 100), PricePoint(T0 + timedelta(minutes=30), 300)]
    curve = PriceCurve(points, fetched_at=T0)
    assert curve.mwh_at(T0 + timedelta(minutes=20)) is None
    assert curve.mwh_at(T0 + timedelta(minutes=30)) == 300


def test_hourly_averages_and_missing_hours() -> None:
    curve = curve_of([100, 200, 300, 400, 10, 20, 30, 40])
    hours = curve.hourly(T0 + timedelta(minutes=20), 5)
    assert [h.start for h in hours] == [T0, T0 + timedelta(hours=1)]
    assert [h.pln_per_mwh for h in hours] == [250.0, 25.0]


def test_curve_validation() -> None:
    with pytest.raises(PriceDataError):
        PriceCurve([], fetched_at=T0)
    with pytest.raises(PriceDataError):
        PriceCurve([PricePoint(T0, 1)], fetched_at=datetime(2026, 1, 1))  # noqa: DTZ001


def test_cheapest_and_most_expensive_hours() -> None:
    curve = curve_of([10] * 4 + [50] * 4 + [30] * 4 + [90] * 4)
    hours = curve.hourly(T0, 4)
    cheapest, priciest = extreme_hours(hours, 2)
    assert [h.pln_per_mwh for h in cheapest] == [10, 30]
    assert [h.pln_per_mwh for h in priciest] == [50, 90]
    assert extreme_hours([], 3) == ([], [])


# --- price model -------------------------------------------------------------


def test_sale_is_credited_at_the_rce_and_never_below_zero() -> None:
    model = PriceModel(sell_factor=0.8)
    assert model.sell(1000) == pytest.approx(0.8)
    assert model.sell(0) == 0
    assert model.sell(-250) == 0  # a negative RCE earns nothing


def test_buy_price_is_fixed_or_the_rce_plus_a_markup() -> None:
    fixed = PriceModel(buy_mode=BuyMode.FIXED)
    assert fixed.buy(1500, 0.95) == pytest.approx(0.95)
    assert fixed.buy(1500, None) is None  # no tariff known: no guess
    dynamic = PriceModel(buy_mode=BuyMode.RCE_PLUS_MARKUP, buy_markup_per_kwh=0.5)
    assert dynamic.buy(1500, 0.95) == pytest.approx(2.0)
    assert dynamic.buy(-200, None) == pytest.approx(0.3)


@pytest.mark.parametrize(
    "bad",
    [
        {"buy_markup_per_kwh": -0.1},
        {"sell_factor": 0},
        {"sell_factor": 3.5},
        {"min_spread_per_kwh": -1},
        {"sell_factor": float("nan")},
    ],
)
def test_price_model_rejects_nonsense(bad: dict[str, Any]) -> None:
    with pytest.raises(PriceDataError):
        PriceModel(**bad)


@given(st.floats(min_value=-1e5, max_value=1e5), st.floats(min_value=0.01, max_value=3))
def test_sale_price_is_never_negative(mwh: float, factor: float) -> None:
    assert PriceModel(sell_factor=factor).sell(mwh) >= 0


# --- outlook -----------------------------------------------------------------


def day_curve() -> PriceCurve:
    """Hourly prices 100, 200, ... for 6 hours from T0 (four quarters each)."""
    prices: list[float] = []
    for hour in range(6):
        prices += [100.0 * (hour + 1)] * 4
    return curve_of(prices)


def test_outlook_is_none_when_the_curve_does_not_cover_now() -> None:
    model = PriceModel()
    assert build_outlook(day_curve(), model, T0 + timedelta(hours=7), 1.0) is None
    assert build_outlook(day_curve(), model, T0 - timedelta(minutes=1), 1.0) is None


def test_outlook_values_for_a_fixed_tariff() -> None:
    now = T0 + timedelta(minutes=10)
    outlook = build_outlook(day_curve(), PriceModel(), now, 0.9)
    assert outlook is not None
    assert outlook.export_now == pytest.approx(0.1)
    assert outlook.import_now == pytest.approx(0.9)
    assert outlook.export_later == pytest.approx((0.2, 0.3, 0.4, 0.5, 0.6))
    assert outlook.import_later == pytest.approx((0.9,) * 5)
    assert outlook.max_export_window == pytest.approx(0.6)
    assert outlook.max_import_later == pytest.approx(0.9)
    assert outlook.min_import_later == pytest.approx(0.9)
    assert not outlook.export_is_peak  # 0.1 against a 0.6 peak ahead


def test_outlook_without_a_tariff_has_no_buy_price() -> None:
    outlook = build_outlook(day_curve(), PriceModel(), T0, None)
    assert outlook is not None
    assert outlook.import_now is None
    assert outlook.import_later == ()
    assert outlook.max_import_later is None
    assert not outlook.import_is_cheap


def test_outlook_for_a_dynamic_tariff_tracks_the_rce() -> None:
    model = PriceModel(buy_mode=BuyMode.RCE_PLUS_MARKUP, buy_markup_per_kwh=0.4)
    outlook = build_outlook(day_curve(), model, T0, None)
    assert outlook is not None
    assert outlook.import_now == pytest.approx(0.5)
    assert outlook.import_later[-1] == pytest.approx(1.0)
    assert outlook.import_is_cheap  # the cheapest hour of the window
    assert outlook.max_import_later == pytest.approx(1.0)
    assert outlook.min_import_later == pytest.approx(0.5)


def test_the_best_price_of_the_window_counts_as_the_peak() -> None:
    now = T0 + timedelta(hours=5, minutes=5)  # the dearest hour, nothing after
    outlook = build_outlook(day_curve(), PriceModel(), now, 1.0)
    assert outlook is not None
    assert outlook.export_later == ()
    assert outlook.export_is_peak
    assert outlook.export_now == pytest.approx(0.6)


def test_negative_rce_is_kept_raw_but_credited_as_zero() -> None:
    curve = curve_of([-80.0] * 4)
    outlook = build_outlook(curve, PriceModel(), T0, 1.0)
    assert outlook is not None
    assert outlook.export_raw_mwh == pytest.approx(-80.0)
    assert outlook.export_now == 0
    assert not outlook.export_is_peak


# --- tariff zones and cycle cost ---------------------------------------------


def test_hour_ranges_are_parsed_and_wrap_midnight() -> None:
    assert parse_hours("22-6,13-15") == ((22, 6), (13, 15))
    assert parse_hours(" 0-24 ") == ((0, 24),)
    ranges = parse_hours("22-6,13-15")
    cheap = [hour for hour in range(24) if in_hours(ranges, hour)]
    assert cheap == [0, 1, 2, 3, 4, 5, 13, 14, 22, 23]


@pytest.mark.parametrize(
    "bad", ["", " ", "abc", "25-3", "5-5", "1-2-3", "a-b", "-", "22", "3-30"]
)
def test_bad_hour_ranges_are_refused(bad: str) -> None:
    with pytest.raises(PriceDataError):
        parse_hours(bad)


SATURDAY_NOON = datetime(2026, 6, 20, 12, 0)  # noqa: DTZ001 - local, time zone free
MONDAY_NOON = datetime(2026, 6, 22, 12, 0)  # noqa: DTZ001
MONDAY_NIGHT = datetime(2026, 6, 22, 23, 0)  # noqa: DTZ001


def test_a_flat_tariff_has_no_zones() -> None:
    model = PriceModel()
    assert model.zone_price(MONDAY_NOON) is None
    assert model.fixed_price(0.8, MONDAY_NOON) == 0.8


def test_two_zone_tariffs_price_the_hours_of_the_day() -> None:
    model = PriceModel(
        tariff_mode=TariffMode.TWO_ZONE,
        zone_cheap_per_kwh=0.4,
        zone_dear_per_kwh=0.9,
        zone_cheap_hours="22-6",
    )
    assert model.zone_price(MONDAY_NIGHT) == 0.4
    assert model.zone_price(MONDAY_NOON) == 0.9
    assert model.zone_price(SATURDAY_NOON) == 0.9  # weekends have no discount here
    assert model.fixed_price(1.23, MONDAY_NOON) == 0.9  # the zone beats the base


def test_the_weekend_tariff_is_cheap_all_weekend() -> None:
    model = PriceModel(tariff_mode=TariffMode.TWO_ZONE_WEEKEND)
    assert model.zone_price(SATURDAY_NOON) == model.zone_cheap_per_kwh
    assert model.zone_price(MONDAY_NOON) == model.zone_dear_per_kwh


@pytest.mark.parametrize(
    "bad",
    [
        {"zone_cheap_per_kwh": 2.0, "zone_dear_per_kwh": 1.0},
        {"zone_cheap_hours": "nonsense"},
        {"cycle_cost_per_kwh": -0.1},
        {"zone_cheap_per_kwh": float("nan")},
    ],
)
def test_tariff_and_cycle_settings_are_validated(bad: dict[str, Any]) -> None:
    with pytest.raises(PriceDataError):
        PriceModel(**bad)


def test_the_outlook_follows_the_tariff_zones_hour_by_hour() -> None:
    model = PriceModel(
        tariff_mode=TariffMode.TWO_ZONE,
        zone_cheap_per_kwh=0.4,
        zone_dear_per_kwh=0.9,
        zone_cheap_hours="1-3",
    )
    local = timezone(timedelta(hours=2))  # 23:00 UTC is 01:00 local
    outlook = build_outlook(day_curve(), model, T0, 5.0, tz=local)
    assert outlook is not None
    assert outlook.import_now == pytest.approx(0.4)  # the zone, not the base 5.0
    # 02:00 is still cheap, 03:00 to 06:00 are dear.
    assert outlook.import_later == pytest.approx((0.4, 0.9, 0.9, 0.9, 0.9))
    assert outlook.import_is_cheap


def test_cycle_cost_raises_the_bar_for_cycling_the_battery() -> None:
    model = PriceModel(min_spread_per_kwh=0.15, cycle_cost_per_kwh=0.25)
    outlook = build_outlook(day_curve(), model, T0, 1.0)
    assert outlook is not None
    assert outlook.cycle_cost == 0.25
    assert outlook.cycle_spread == pytest.approx(0.40)


def test_zone_prices_are_the_cost_thresholds() -> None:
    zones = PriceModel(tariff_mode=TariffMode.TWO_ZONE)
    assert zones.zone_thresholds(0.9) == (0.45, 0.95)
    assert PriceModel().zone_thresholds(0.9) is None  # flat tariff
    same = PriceModel(
        tariff_mode=TariffMode.TWO_ZONE,
        zone_cheap_per_kwh=0.7,
        zone_dear_per_kwh=0.7,
    )
    assert same.zone_thresholds(0.9) is None


def test_a_narrow_zone_difference_does_not_charge_from_the_grid() -> None:
    narrow = PriceModel(
        tariff_mode=TariffMode.TWO_ZONE,
        zone_cheap_per_kwh=0.80,
        zone_dear_per_kwh=0.95,
    )
    assert narrow.zone_thresholds(0.9) == (None, 0.95)

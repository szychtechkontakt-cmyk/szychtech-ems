"""Tests for engine.units."""

from __future__ import annotations

import math
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.units import (
    ENERGY_FACTORS,
    POWER_FACTORS,
    UnitError,
    average_power_w,
    energy_wh,
    ensure_finite,
    to_percent,
    to_price_per_kwh,
    to_watt_hours,
    to_watts,
)

finite = st.floats(min_value=-1e9, max_value=1e9, allow_nan=False)


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (1500, "W", 1500.0),
        (1.5, "kW", 1500.0),
        (0.0015, "MW", 1500.0),
        (1500000, "mW", 1500.0),
        (-2.9, "kW", -2900.0),
    ],
)
def test_to_watts(value: float, unit: str, expected: float) -> None:
    assert to_watts(value, unit) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [(10, "kWh", 10000.0), (500, "Wh", 500.0), (0.01, "MWh", 10000.0)],
)
def test_to_watt_hours(value: float, unit: str, expected: float) -> None:
    assert to_watt_hours(value, unit) == pytest.approx(expected)


@pytest.mark.parametrize("unit", ["kw", "KW", "w", "", " W", "kWh", "A", "VA"])
def test_unknown_or_wrong_case_power_unit_is_rejected(unit: str) -> None:
    """No guessing: "mw" could mean milliwatt or megawatt."""
    with pytest.raises(UnitError):
        to_watts(1, unit)


@pytest.mark.parametrize("unit", ["kwh", "W", "J", ""])
def test_unknown_energy_unit_is_rejected(unit: str) -> None:
    with pytest.raises(UnitError):
        to_watt_hours(1, unit)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_values_are_rejected(value: float) -> None:
    with pytest.raises(UnitError):
        to_watts(value, "W")


@pytest.mark.parametrize("value", ["12", None, True])
def test_non_numbers_are_rejected(value: object) -> None:
    with pytest.raises(UnitError):
        ensure_finite(value)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [0, 55.5, 100])
def test_percent_accepts_valid_soc(value: float) -> None:
    assert to_percent(value) == value


@pytest.mark.parametrize(("value", "unit"), [(-0.1, "%"), (100.1, "%"), (50, "")])
def test_percent_rejects_invalid_soc(value: float, unit: str) -> None:
    with pytest.raises(UnitError):
        to_percent(value, unit)


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (0.95, "PLN/kWh", (0.95, "PLN")),
        (450, "PLN/MWh", (0.45, "PLN")),
        (-20, "EUR/MWh", (-0.02, "EUR")),
        (0.0003, "zł/Wh", (0.3, "zł")),
    ],
)
def test_price_per_kwh(value: float, unit: str, expected: tuple[float, str]) -> None:
    price, currency = to_price_per_kwh(value, unit)
    assert price == pytest.approx(expected[0])
    assert currency == expected[1]


@pytest.mark.parametrize("unit", ["PLN", "/kWh", "PLN/kW", "kWh"])
def test_invalid_price_unit_is_rejected(unit: str) -> None:
    with pytest.raises(UnitError):
        to_price_per_kwh(1, unit)


def test_energy_from_power_and_time_step() -> None:
    assert energy_wh(3000, timedelta(minutes=15)) == pytest.approx(750.0)
    assert energy_wh(-1200, timedelta(seconds=30)) == pytest.approx(-10.0)


@pytest.mark.parametrize("duration", [timedelta(0), timedelta(seconds=-5)])
def test_time_step_must_be_positive(duration: timedelta) -> None:
    with pytest.raises(UnitError):
        energy_wh(1000, duration)
    with pytest.raises(UnitError):
        average_power_w(1000, duration)


@given(
    value=finite,
    unit=st.sampled_from(sorted(POWER_FACTORS)),
)
def test_power_conversion_is_linear(value: float, unit: str) -> None:
    watts = to_watts(value, unit)
    assert watts == pytest.approx(value * POWER_FACTORS[unit])
    assert math.copysign(1, watts) == math.copysign(1, value) or watts == 0


@given(value=finite, unit=st.sampled_from(sorted(ENERGY_FACTORS)))
def test_energy_conversion_is_linear(value: float, unit: str) -> None:
    assert to_watt_hours(value, unit) == pytest.approx(value * ENERGY_FACTORS[unit])


@given(
    power=st.floats(min_value=-1e6, max_value=1e6, allow_nan=False),
    seconds=st.integers(min_value=1, max_value=7 * 24 * 3600),
)
def test_energy_and_average_power_round_trip(power: float, seconds: int) -> None:
    step = timedelta(seconds=seconds)
    assert average_power_w(energy_wh(power, step), step) == pytest.approx(
        power, abs=1e-6
    )

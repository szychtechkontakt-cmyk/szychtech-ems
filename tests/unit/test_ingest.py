"""Tests for engine.ingest (raw sensor states -> readings)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from engine.ingest import IngestIssue, RawState, build_snapshot, ingest
from engine.models import Quantity

NOW = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)


def raw(state: str, unit: str | None = "W", age_s: float = 0) -> RawState:
    return RawState(
        source="sensor.test",
        state=state,
        unit=unit,
        updated_at=NOW - timedelta(seconds=age_s),
    )


@pytest.mark.parametrize(
    ("quantity", "state", "unit", "expected"),
    [
        (Quantity.PV_POWER, "4200", "W", 4200.0),
        (Quantity.PV_POWER, "4.2", "kW", 4200.0),
        (Quantity.GRID_POWER, "-2.9", "kW", -2900.0),
        (Quantity.BATTERY_SOC, "65", "%", 65.0),
        (Quantity.BATTERY_SOC, "65", None, 65.0),
        (Quantity.IMPORT_PRICE, "450", "PLN/MWh", 0.45),
        (Quantity.EXPORT_PRICE, "0.3", "zł/kWh", 0.3),
    ],
)
def test_valid_states_are_converted(
    quantity: Quantity, state: str, unit: str | None, expected: float
) -> None:
    result = ingest(quantity, raw(state, unit))
    assert result.issue is None
    assert result.reading is not None
    assert result.reading.value == pytest.approx(expected)
    assert result.reading.source == "sensor.test"
    assert not result.reading.simulated


@pytest.mark.parametrize("state", ["unknown", "unavailable", "", "None"])
def test_unavailable_states(state: str) -> None:
    result = ingest(Quantity.PV_POWER, raw(state))
    assert result.reading is None
    assert result.issue is IngestIssue.UNAVAILABLE


@pytest.mark.parametrize("state", ["abc", "12,5", "nan", "inf"])
def test_non_numeric_states(state: str) -> None:
    assert ingest(Quantity.PV_POWER, raw(state)).issue is IngestIssue.NOT_NUMERIC


@pytest.mark.parametrize("unit", [None, "kWh", "A", "kw"])
def test_wrong_power_units(unit: str | None) -> None:
    result = ingest(Quantity.PV_POWER, raw("100", unit))
    assert result.reading is None
    assert result.issue is IngestIssue.BAD_UNIT


def test_soc_out_of_range() -> None:
    result = ingest(Quantity.BATTERY_SOC, raw("120", "%"))
    assert result.issue is IngestIssue.OUT_OF_RANGE


def test_soc_with_wrong_unit() -> None:
    assert ingest(Quantity.BATTERY_SOC, raw("50", "kWh")).issue is IngestIssue.BAD_UNIT


def test_missing_source() -> None:
    assert ingest(Quantity.PV_POWER, None).issue is IngestIssue.MISSING_SOURCE


def test_small_negative_pv_noise_becomes_zero() -> None:
    result = ingest(Quantity.PV_POWER, raw("-12"))
    assert result.reading is not None
    assert result.reading.value == 0


def test_large_negative_pv_is_rejected() -> None:
    assert ingest(Quantity.PV_POWER, raw("-500")).issue is IngestIssue.OUT_OF_RANGE


def test_sign_inversion_for_vendor_conventions() -> None:
    """Some inverters report export as positive grid power."""
    result = ingest(Quantity.GRID_POWER, raw("2900"), invert=True)
    assert result.reading is not None
    assert result.reading.value == -2900
    # Inversion never applies to quantities that have no sign.
    pv = ingest(Quantity.PV_POWER, raw("100"), invert=True)
    assert pv.reading is not None
    assert pv.reading.value == 100


def test_build_snapshot_keeps_only_usable_readings() -> None:
    snapshot, results = build_snapshot(
        NOW,
        {
            Quantity.PV_POWER: raw("4.2", "kW"),
            Quantity.LOAD_POWER: raw("unavailable"),
            Quantity.GRID_POWER: raw("2900"),
            Quantity.BATTERY_SOC: raw("65", "%", age_s=600),
            Quantity.EV_POWER: None,
        },
        inverted=frozenset({Quantity.GRID_POWER}),
    )
    assert snapshot.fresh_value(Quantity.PV_POWER, timedelta(minutes=5)) == 4200
    assert snapshot.get(Quantity.LOAD_POWER) is None
    assert snapshot.fresh_value(Quantity.GRID_POWER, timedelta(minutes=5)) == -2900
    # Stale readings are kept but never "fresh"; the optimiser ignores them.
    assert snapshot.age(Quantity.BATTERY_SOC) == timedelta(minutes=10)
    assert snapshot.fresh_value(Quantity.BATTERY_SOC, timedelta(minutes=5)) is None
    assert results[Quantity.LOAD_POWER].issue is IngestIssue.UNAVAILABLE
    assert results[Quantity.EV_POWER].issue is IngestIssue.MISSING_SOURCE
    assert not snapshot.has_simulated_data


def test_far_future_timestamp_is_rejected() -> None:
    snapshot, results = build_snapshot(NOW, {Quantity.PV_POWER: raw("100", age_s=-600)})
    assert snapshot.get(Quantity.PV_POWER) is None
    assert results[Quantity.PV_POWER].issue is IngestIssue.FUTURE_TIMESTAMP


def test_small_clock_skew_is_accepted() -> None:
    snapshot, _ = build_snapshot(NOW, {Quantity.PV_POWER: raw("100", age_s=-20)})
    assert snapshot.get(Quantity.PV_POWER) is not None

"""Tests for recommendations, strategy selection and preferences in HA."""

from __future__ import annotations

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, CONF_NAME
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache,
)

from custom_components.szychtech_ems.const import (
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)

RECOMMENDATION = "sensor.dom_recommendation"
BATTERY_POWER = "sensor.dom_recommended_battery_power"
SAFETY = "sensor.dom_safety_check"
STRATEGY = "select.dom_strategy"
EXPENSIVE = "number.dom_expensive_energy_price"
CHEAP = "number.dom_cheap_energy_price"


async def _setup(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    when: str,
    changes: dict[str, float] | None = None,
) -> MockConfigEntry:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(when)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"},
        options={**SIMULATION_DEFAULTS, **(changes or {})},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def test_noon_recommends_charging_from_pv(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 13:00:00+00:00")

    rec = _state(hass, RECOMMENDATION)
    assert rec.state == "charge_from_pv_surplus"
    assert "because production exceeds consumption" in rec.attributes["explanation"]
    assert rec.attributes["executed"] is False
    assert rec.attributes["based_on_simulation"] is True
    assert rec.attributes["strategy"] == "self_consumption"

    assert float(_state(hass, BATTERY_POWER).state) > 0
    assert _state(hass, SAFETY).state == "approved"


async def test_night_self_consumption_discharges(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 02:00:00+00:00")
    assert _state(hass, RECOMMENDATION).state == "discharge_to_cover_load"
    assert float(_state(hass, BATTERY_POWER).state) < 0


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        # No sun: the dear evening has to be bought for at night.
        ({"pv_peak_kw": 0.0, "battery_initial_soc": 15.0}, "charge_from_grid_cheap"),
        # A sunny day lies between the night and the dear evening.
        ({}, "hold_for_expensive_hours"),
    ],
)
async def test_cost_strategy_at_a_cheap_night(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    changes: dict[str, float],
    reason: str,
) -> None:
    await _setup(hass, freezer, "2026-06-21 02:00:00+00:00", changes)

    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: STRATEGY, "option": "cost"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert _state(hass, STRATEGY).state == "cost"
    rec = _state(hass, RECOMMENDATION)
    assert rec.state == reason
    assert rec.attributes["strategy"] == "cost"
    power = float(_state(hass, BATTERY_POWER).state)
    assert power > 0 if reason == "charge_from_grid_cheap" else power == 0


async def test_invalid_price_thresholds_are_rejected(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 12:00:00+00:00")
    assert float(_state(hass, CHEAP).state) == pytest.approx(0.6)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number",
            "set_value",
            {ATTR_ENTITY_ID: EXPENSIVE, "value": 0.5},
            blocking=True,
        )
    assert float(_state(hass, EXPENSIVE).state) == pytest.approx(1.2)


async def test_strategy_is_restored_after_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    mock_restore_cache(hass, [State(STRATEGY, "reserve")])
    entry = await _setup(hass, freezer, "2026-06-21 12:00:00+00:00")

    assert _state(hass, STRATEGY).state == "reserve"
    assert entry.runtime_data.preferences.strategy.value == "reserve"


async def test_entities_mode_has_no_plan_yet(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert _state(hass, RECOMMENDATION).state == "unavailable"

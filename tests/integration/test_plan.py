"""The plan ahead in Home Assistant: sensors, picture and dashboard."""

from __future__ import annotations

import itertools
from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.szychtech_ems.const import (
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)
from custom_components.szychtech_ems.engine.optimizer import Strategy
from custom_components.szychtech_ems.planning import hour_starts


async def _setup(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Warsaw")
    freezer.move_to("2026-06-21 12:30:00+00:00")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"},
        options=dict(SIMULATION_DEFAULTS),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def test_plan_and_comparison_sensors(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)

    plan = _state(hass, "sensor.dom_plan_expected_cost")
    float(plan.state)
    assert len(plan.attributes["hours"]) == 24
    assert plan.attributes["consumption_source"] == "simulation"

    best = _state(hass, "sensor.dom_cheapest_strategy")
    results = best.attributes["results"]
    assert set(results) == {s.value for s in Strategy}
    assert results[best.state] <= min(results.values()) + 0.01

    assert entry.runtime_data.data.planning is not None


async def test_appliance_windows_are_in_the_future_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer)
    for key in ("water_heater", "washing_machine", "dishwasher", "heat_pump"):
        state = _state(hass, f"sensor.dom_best_start_{key}")
        assert state.state not in ("unknown", "unavailable")
        assert state.attributes["saving"] >= 0


async def test_plan_picture_is_an_svg(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer)
    entity = hass.data["entity_components"]["image"].get_entity("image.dom_plan_chart")
    assert entity is not None
    picture = await entity.async_image()
    assert picture is not None
    assert picture.startswith(b"<svg")
    assert b"polyline" in picture


async def test_hours_do_not_repeat_when_the_clocks_change(
    hass: HomeAssistant,
) -> None:
    await hass.config.async_set_time_zone("Europe/Warsaw")
    from homeassistant.util import dt as dt_util

    start = dt_util.parse_datetime("2026-10-24 23:30:00+00:00")
    assert start is not None
    starts = hour_starts(start)
    gaps = {
        dt_util.as_utc(b) - dt_util.as_utc(a) for a, b in itertools.pairwise(starts)
    }
    assert gaps == {timedelta(hours=1)}

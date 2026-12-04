"""Tests for setting up, refreshing, unloading and removing the integration."""

from __future__ import annotations

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.szychtech_ems.const import DEFAULT_UPDATE_INTERVAL, DOMAIN
from custom_components.szychtech_ems.coordinator import EmsCoordinator

STATUS_ENTITY = "sensor.dom_status"


async def test_setup_and_unload(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    entry = init_integration
    assert entry.state is ConfigEntryState.LOADED
    assert isinstance(entry.runtime_data, EmsCoordinator)
    assert hass.states.get(STATUS_ENTITY) is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    state = hass.states.get(STATUS_ENTITY)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE


async def test_remove_entry(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    assert await hass.config_entries.async_remove(init_integration.entry_id)
    await hass.async_block_till_done()

    assert hass.config_entries.async_entries(DOMAIN) == []
    assert hass.states.get(STATUS_ENTITY) is None


async def test_coordinator_refreshes_periodically(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    coordinator: EmsCoordinator = init_integration.runtime_data
    assert coordinator.data.update_count == 1

    freezer.tick(DEFAULT_UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert coordinator.data.update_count == 2

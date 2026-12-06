"""Tests for the diagnostic sensors."""

from __future__ import annotations

import pytest
from homeassistant.const import CONF_NAME, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.szychtech_ems.const import (
    CONF_SOURCE_MODE,
    DOMAIN,
    MANUFACTURER,
    SourceMode,
)

EXPECTED_STATES = {
    "sensor.dom_status": "ok",
    "sensor.dom_operating_mode": "monitoring",
    "sensor.dom_data_source": "simulation",
}


async def test_sensor_states(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    for entity_id, expected in EXPECTED_STATES.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == expected

    last_update = hass.states.get("sensor.dom_last_update")
    assert last_update is not None
    assert dt_util.parse_datetime(last_update.state) is not None


async def test_diagnostic_sensors_have_unique_ids(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    init_integration: MockConfigEntry,
) -> None:
    entries = er.async_entries_for_config_entry(
        entity_registry, init_integration.entry_id
    )
    diagnostic = [e for e in entries if e.entity_category is EntityCategory.DIAGNOSTIC]
    assert len(diagnostic) == 5  # status, modes, source, RCE status
    unique_ids = [e.unique_id for e in entries]
    assert len(unique_ids) == len(set(unique_ids))
    assert all(uid.startswith(f"{init_integration.entry_id}_") for uid in unique_ids)


async def test_device_is_registered(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    init_integration: MockConfigEntry,
) -> None:
    devices = dr.async_entries_for_config_entry(
        device_registry, init_integration.entry_id
    )
    main = [d for d in devices if (DOMAIN, init_integration.entry_id) in d.identifiers]
    assert len(main) == 1
    device = main[0]
    assert device.name == "Dom"
    assert device.manufacturer == MANUFACTURER
    assert device.sw_version is not None


@pytest.mark.parametrize("source_mode", list(SourceMode))
async def test_operating_mode_is_always_monitoring(
    hass: HomeAssistant, source_mode: SourceMode
) -> None:
    """Safety: no configuration may start the EMS in a control mode."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: source_mode.value},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.dom_operating_mode")
    assert state is not None
    assert state.state == "monitoring"
    source = hass.states.get("sensor.dom_data_source")
    assert source is not None
    assert source.state == source_mode.value

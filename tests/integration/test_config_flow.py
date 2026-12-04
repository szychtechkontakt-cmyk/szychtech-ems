"""Tests for the SzychTech EMS config flow and options flow."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.szychtech_ems.const import (
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_MIN_SOC,
    CONF_PV_PEAK_KW,
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)


async def _start(hass: HomeAssistant) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    return dict(result)


async def test_entities_flow_creates_entry_directly(hass: HomeAssistant) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "  Dom  ", CONF_SOURCE_MODE: "ha_entities"},
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Dom"
    assert result["data"] == {CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"}


async def test_simulation_flow_asks_for_installation(hass: HomeAssistant) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "simulation"

    options = {**SIMULATION_DEFAULTS, CONF_PV_PEAK_KW: 8.0}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], options)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"}
    assert result["options"][CONF_PV_PEAK_KW] == 8.0


async def test_invalid_simulation_shows_error_and_recovers(
    hass: HomeAssistant,
) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"}
    )
    bad = {**SIMULATION_DEFAULTS, CONF_BATTERY_MIN_SOC: 90, CONF_BATTERY_MAX_SOC: 20}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], bad)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_simulation"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(SIMULATION_DEFAULTS)
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_empty_name_shows_error_and_recovers(hass: HomeAssistant) -> None:
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "   ", CONF_SOURCE_MODE: "ha_entities"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_NAME: "invalid_name"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Garaż", CONF_SOURCE_MODE: "ha_entities"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Garaż"


async def test_duplicate_name_aborts(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)

    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow_updates_and_reloads(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(init_integration.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    new_options = {**SIMULATION_DEFAULTS, CONF_PV_PEAK_KW: 12.0}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], new_options
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert init_integration.options[CONF_PV_PEAK_KW] == 12.0
    coordinator = init_integration.runtime_data
    assert coordinator.simulation_config is not None
    assert coordinator.simulation_config.pv_peak_w == 12000


async def test_options_flow_rejects_invalid_values(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(init_integration.entry_id)
    bad = {**SIMULATION_DEFAULTS, CONF_BATTERY_MIN_SOC: 95, CONF_BATTERY_MAX_SOC: 95}
    result = await hass.config_entries.options.async_configure(result["flow_id"], bad)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_simulation"}


async def test_options_flow_not_available_for_entities_mode(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_options"

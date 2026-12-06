"""Tests for the diagnostics download."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.szychtech_ems.diagnostics import (
    async_get_config_entry_diagnostics,
)


async def test_diagnostics(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    result = await async_get_config_entry_diagnostics(hass, init_integration)

    assert result["entry"]["title"] == "Dom"
    assert result["entry"]["version"] == "1.1"
    assert result["last_update_success"] is True
    assert result["data"]["operating_mode"] == "monitoring"
    assert result["data"]["source_mode"] == "simulation"
    assert result["data"]["update_count"] == 1
    assert result["control"]["mode"] == "monitoring"
    assert result["control"]["armed"] is False
    assert result["control"]["real_hardware_reachable"] is False
    assert result["simulation"]["status"] == "running"
    assert "pv_w" in result["simulation"]["flows"]
    # The download must be plain JSON.
    json.dumps(result)

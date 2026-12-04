"""Fixtures for Home Assistant integration tests.

Requires pytest-homeassistant-custom-component (requirements_test_ha.txt),
which provides the ``hass`` and ``enable_custom_integrations`` fixtures.
"""

from __future__ import annotations

import pytest
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.szychtech_ems.const import (
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
    SourceMode,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load integrations from custom_components."""


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """A config entry for an installation named "Dom" in simulation mode."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: SourceMode.SIMULATION.value},
        options=dict(SIMULATION_DEFAULTS),
        version=1,
        minor_version=1,
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration with ``mock_config_entry``."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry

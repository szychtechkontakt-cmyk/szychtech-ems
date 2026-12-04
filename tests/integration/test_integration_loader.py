"""Home Assistant can discover the custom integration and read its manifest."""

from __future__ import annotations

from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from custom_components.szychtech_ems.const import DOMAIN

# Oldest Home Assistant release the test suite may run against. Raise it from
# time to time, so CI never silently tests an outdated core.
MIN_TESTED_HA = (2026, 10)


def test_home_assistant_under_test_is_recent() -> None:
    assert (MAJOR_VERSION, MINOR_VERSION) >= MIN_TESTED_HA


async def test_integration_is_discovered(hass: HomeAssistant) -> None:
    integration = await async_get_integration(hass, DOMAIN)

    assert integration.domain == DOMAIN
    assert integration.name == "SzychTech EMS"
    assert integration.version is not None

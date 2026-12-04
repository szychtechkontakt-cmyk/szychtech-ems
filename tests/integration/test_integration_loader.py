"""Home Assistant can discover the custom integration and read its manifest."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from custom_components.szychtech_ems.const import DOMAIN


async def test_integration_is_discovered(hass: HomeAssistant) -> None:
    integration = await async_get_integration(hass, DOMAIN)

    assert integration.domain == DOMAIN
    assert integration.name == "SzychTech EMS"
    assert integration.version is not None

"""SzychTech EMS - energy management integration for Home Assistant.

The optimisation engine lives in the ``engine`` subpackage and never imports
Home Assistant. This module only wires the config entry to the coordinator
and the entity platforms.
"""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import EmsCoordinator, SzychEmsConfigEntry

PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SELECT, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: SzychEmsConfigEntry) -> bool:
    """Set up SzychTech EMS from a config entry."""
    integration = await async_get_integration(hass, DOMAIN)
    coordinator = EmsCoordinator(hass, entry, str(integration.version))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SzychEmsConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_options_updated(
    hass: HomeAssistant, entry: SzychEmsConfigEntry
) -> None:
    """Reload the entry so changed options take effect."""
    await hass.config_entries.async_reload(entry.entry_id)

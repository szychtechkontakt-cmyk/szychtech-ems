"""SzychTech EMS - energy management integration for Home Assistant.

The optimisation engine lives in the ``engine`` subpackage and never imports
Home Assistant. This module only wires the config entry to the coordinator
and the entity platforms, and provides the ``export_dashboard`` service.
"""

from __future__ import annotations

import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import CONF_SOURCE_MODE, DOMAIN, SourceMode
from .coordinator import EmsCoordinator, SzychEmsConfigEntry
from .dashboard import (
    LANGUAGES,
    ids_from_registry,
    language_for,
    render_entities,
)
from .engine.control import ControlMode

PLATFORMS: list[Platform] = [
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_EXPORT_DASHBOARD = "export_dashboard"
ATTR_CONFIG_ENTRY = "config_entry"
ATTR_LANGUAGE = "language"
EXPORT_DASHBOARD_SCHEMA = probatio.Schema(
    {
        probatio.Optional(ATTR_CONFIG_ENTRY): str,
        probatio.Optional(ATTR_LANGUAGE): probatio.In(list(LANGUAGES)),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the export service."""

    async def export_dashboard(call: ServiceCall) -> ServiceResponse:
        return _export_dashboard(call.hass, call.data)

    hass.services.async_register(
        DOMAIN,
        SERVICE_EXPORT_DASHBOARD,
        export_dashboard,
        schema=EXPORT_DASHBOARD_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


def _export_dashboard(hass: HomeAssistant, data: dict[str, str]) -> ServiceResponse:
    """Dashboard YAML built from the entities that really exist.

    Entity ids come from the entity registry, so the result is right in every
    Home Assistant language and after renames.
    """
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    wanted = data.get(ATTR_CONFIG_ENTRY)
    if wanted is not None:
        entries = [entry for entry in entries if entry.entry_id == wanted]
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_installation"
        )
    if len(entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="choose_installation"
        )

    entry = entries[0]
    registry = er.async_get(hass)
    entities = ids_from_registry(
        entry.entry_id,
        (
            (item.unique_id, item.entity_id)
            for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            if item.disabled_by is None
        ),
    )
    simulation = entry.data[CONF_SOURCE_MODE] == SourceMode.SIMULATION
    language = data.get(ATTR_LANGUAGE) or language_for(hass.config.language)
    return {
        "installation": entry.title,
        "language": language,
        "yaml": render_entities(entities, simulation=simulation, language=language),
    }


async def async_setup_entry(hass: HomeAssistant, entry: SzychEmsConfigEntry) -> bool:
    """Set up SzychTech EMS from a config entry."""
    integration = await async_get_integration(hass, DOMAIN)
    coordinator = EmsCoordinator(hass, entry, str(integration.version))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    defaults = (coordinator.preferences, coordinator.price_model)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The first refresh above ran in the safe default state (monitoring, not
    # stopped). The mode, the stop switch and the settings restore their saved
    # state while the platforms are set up; only now, with everything restored,
    # are the state shown, commands processed and events logged, so a stopped
    # EMS never sends one command on its way up.
    restored = (
        coordinator.gate.mode is not ControlMode.MONITORING
        or coordinator.gate.stopped
        or coordinator.rce_enabled
        or (coordinator.preferences, coordinator.price_model) != defaults
    )
    coordinator.ready = True
    if restored:
        await coordinator.async_refresh()
    else:
        coordinator.publish_events(coordinator.data)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SzychEmsConfigEntry) -> bool:
    """Unload a config entry; devices are handed back to their own logic."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.gate.async_shutdown()
    return unloaded


async def _async_options_updated(
    hass: HomeAssistant, entry: SzychEmsConfigEntry
) -> None:
    """Reload the entry so changed options take effect."""
    await hass.config_entries.async_reload(entry.entry_id)

"""Diagnostics download for SzychTech EMS."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import SzychEmsConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SzychEmsConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    The entry holds no secrets yet. Once credentials or addresses appear,
    redact them here with ``async_redact_data``.
    """
    coordinator = entry.runtime_data
    return {
        "entry": {
            "title": entry.title,
            "version": f"{entry.version}.{entry.minor_version}",
            "data": dict(entry.data),
        },
        "integration_version": coordinator.integration_version,
        "last_update_success": coordinator.last_update_success,
        "data": asdict(coordinator.data) if coordinator.data else None,
    }

"""Base entities for SzychTech EMS."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import EmsCoordinator

SIMULATOR_MODEL = "Simulator"


class SzychEmsEntity(CoordinatorEntity[EmsCoordinator]):
    """Entity of the EMS device itself."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: EmsCoordinator, description: EntityDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
            sw_version=coordinator.integration_version,
            entry_type=DeviceEntryType.SERVICE,
        )


class SzychEmsSimulatedEntity(SzychEmsEntity):
    """Entity of the virtual installation, clearly marked as simulated.

    Lives on a separate "<name> simulation" device and always carries the
    attribute ``simulated: true``, so simulated values can never be mistaken
    for real measurements.
    """

    def __init__(
        self, coordinator: EmsCoordinator, description: EntityDescription
    ) -> None:
        super().__init__(coordinator, description)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_simulation_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_simulation")},
            translation_key="simulator",
            translation_placeholders={"name": entry.title},
            manufacturer=MANUFACTURER,
            model=SIMULATOR_MODEL,
            sw_version=coordinator.integration_version,
            entry_type=DeviceEntryType.SERVICE,
            via_device=(DOMAIN, entry.entry_id),
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"simulated": True}

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.simulation is not None

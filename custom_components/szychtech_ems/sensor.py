"""Diagnostic sensors for SzychTech EMS."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import EmsStatus, OperatingMode, SourceMode
from .coordinator import EmsDiagnosticData, SzychEmsConfigEntry
from .entity import SzychEmsEntity

# Coordinator-based entities do not poll on their own.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SzychEmsSensorEntityDescription(SensorEntityDescription):
    """Sensor description with a function extracting the value."""

    value_fn: Callable[[EmsDiagnosticData], StateType | datetime]


DIAGNOSTIC_SENSORS: tuple[SzychEmsSensorEntityDescription, ...] = (
    SzychEmsSensorEntityDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=[status.value for status in EmsStatus],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.status.value,
    ),
    SzychEmsSensorEntityDescription(
        key="operating_mode",
        translation_key="operating_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.value for mode in OperatingMode],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.operating_mode.value,
    ),
    SzychEmsSensorEntityDescription(
        key="source_mode",
        translation_key="source_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.value for mode in SourceMode],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.source_mode.value,
    ),
    SzychEmsSensorEntityDescription(
        key="last_update",
        translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.last_update,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SzychEmsSensor(coordinator, description) for description in DIAGNOSTIC_SENSORS
    )


class SzychEmsSensor(SzychEmsEntity, SensorEntity):
    """A sensor reading one value from the coordinator data."""

    entity_description: SzychEmsSensorEntityDescription

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value_fn(self.coordinator.data)

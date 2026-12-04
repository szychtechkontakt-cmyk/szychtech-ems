"""Optimiser preferences adjustable from the UI."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntityDescription,
    NumberMode,
    RestoreNumber,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import EmsCoordinator, SzychEmsConfigEntry
from .engine.models import InvalidDataError
from .entity import SzychEmsEntity

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PreferenceNumberDescription(NumberEntityDescription):
    """A number bound to one field of the optimiser Preferences."""

    preference: str
    price: bool = False


PREFERENCE_NUMBERS: tuple[PreferenceNumberDescription, ...] = (
    PreferenceNumberDescription(
        key="reserve_soc",
        translation_key="reserve_soc",
        preference="reserve_soc_pct",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
    ),
    PreferenceNumberDescription(
        key="cheap_price",
        translation_key="cheap_price",
        preference="cheap_price",
        native_min_value=-5,
        native_max_value=10,
        native_step=0.01,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
    PreferenceNumberDescription(
        key="expensive_price",
        translation_key="expensive_price",
        preference="expensive_price",
        native_min_value=-5,
        native_max_value=10,
        native_step=0.01,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        PreferenceNumber(entry.runtime_data, description)
        for description in PREFERENCE_NUMBERS
    )


class PreferenceNumber(SzychEmsEntity, RestoreNumber):
    """Optimiser preference; restored after a restart."""

    entity_description: PreferenceNumberDescription

    def __init__(
        self, coordinator: EmsCoordinator, description: PreferenceNumberDescription
    ) -> None:
        super().__init__(coordinator, description)
        if description.price:
            self._attr_native_unit_of_measurement = f"{coordinator.currency}/kWh"

    @property
    def native_value(self) -> float | None:
        value = getattr(
            self.coordinator.preferences, self.entity_description.preference
        )
        return float(value) if value is not None else None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is None or last.native_value is None:
            return
        try:
            self.coordinator.update_preferences(
                **{self.entity_description.preference: last.native_value}
            )
        except InvalidDataError as err:
            _LOGGER.warning(
                "Ignoring restored %s=%s: %s",
                self.entity_description.key,
                last.native_value,
                err,
            )
            return
        await self.coordinator.async_request_refresh()

    async def async_set_native_value(self, value: float) -> None:
        try:
            self.coordinator.update_preferences(
                **{self.entity_description.preference: value}
            )
        except InvalidDataError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_preference",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_request_refresh()

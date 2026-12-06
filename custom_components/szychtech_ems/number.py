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
    # Which settings object holds the field: the optimiser preferences, the
    # market price model ("price_model") or the alert settings ("alerts").
    target: str = "preferences"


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
    PreferenceNumberDescription(
        key="rce_buy_markup",
        translation_key="rce_buy_markup",
        preference="buy_markup_per_kwh",
        target="price_model",
        native_min_value=0,
        native_max_value=5,
        native_step=0.01,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
    PreferenceNumberDescription(
        key="rce_sell_factor",
        translation_key="rce_sell_factor",
        preference="sell_factor",
        target="price_model",
        native_min_value=0.1,
        native_max_value=3,
        native_step=0.05,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
    PreferenceNumberDescription(
        key="cycle_cost",
        translation_key="cycle_cost",
        preference="cycle_cost_per_kwh",
        target="price_model",
        native_min_value=0,
        native_max_value=5,
        native_step=0.01,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
    PreferenceNumberDescription(
        key="zone_cheap_price",
        translation_key="zone_cheap_price",
        preference="zone_cheap_per_kwh",
        target="price_model",
        native_min_value=-5,
        native_max_value=20,
        native_step=0.01,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
    PreferenceNumberDescription(
        key="zone_dear_price",
        translation_key="zone_dear_price",
        preference="zone_dear_per_kwh",
        target="price_model",
        native_min_value=-5,
        native_max_value=20,
        native_step=0.01,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
    PreferenceNumberDescription(
        key="alert_price",
        translation_key="alert_price",
        preference="price_per_kwh",
        target="alerts",
        native_min_value=0,
        native_max_value=20,
        native_step=0.05,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        price=True,
    ),
    PreferenceNumberDescription(
        key="min_spread",
        translation_key="min_spread",
        preference="min_spread_per_kwh",
        target="price_model",
        native_min_value=0,
        native_max_value=5,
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

    def _read(self) -> float | None:
        description = self.entity_description
        settings = {
            "price_model": self.coordinator.price_model,
            "alerts": self.coordinator.alert_settings,
        }.get(description.target, self.coordinator.preferences)
        value = getattr(settings, description.preference)
        return float(value) if value is not None else None

    def _write(self, value: float) -> None:
        """Apply ``value``; raises InvalidDataError if it is not valid."""
        description = self.entity_description
        change = {description.preference: value}
        if description.target == "price_model":
            self.coordinator.update_price_model(**change)
        elif description.target == "alerts":
            self.coordinator.update_alert_settings(**change)
        else:
            self.coordinator.update_preferences(**change)

    @property
    def native_value(self) -> float | None:
        return self._read()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is None or last.native_value is None:
            return
        try:
            self._write(last.native_value)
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
            self._write(value)
        except InvalidDataError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_preference",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_request_refresh()

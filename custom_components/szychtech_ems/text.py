"""Text settings of SzychTech EMS: the hours of the cheap tariff zone."""

from __future__ import annotations

import logging

from homeassistant.components.text import (
    TextEntity,
    TextEntityDescription,
    TextMode,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN
from .coordinator import SzychEmsConfigEntry
from .engine.models import InvalidDataError
from .entity import SzychEmsEntity

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0

ZONE_HOURS_DESCRIPTION = TextEntityDescription(
    key="zone_cheap_hours",
    translation_key="zone_cheap_hours",
    entity_category=EntityCategory.CONFIG,
    native_min=1,
    native_max=60,
    mode=TextMode.TEXT,
    pattern=r"^[0-9,\- ]+$",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ZoneHoursText(entry.runtime_data, ZONE_HOURS_DESCRIPTION)])


class ZoneHoursText(SzychEmsEntity, TextEntity, RestoreEntity):
    """Local hours of the cheap tariff zone, such as "22-6,13-15" (a range runs
    from its first hour up to, but not including, its last, and may wrap
    midnight). Check your own distributor's hours. Restored after a restart."""

    @property
    def native_value(self) -> str:
        return self.coordinator.price_model.zone_cheap_hours

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None or not last.state or last.state in ("unknown", "unavailable"):
            return
        try:
            self.coordinator.update_price_model(zone_cheap_hours=last.state)
        except InvalidDataError as err:
            _LOGGER.warning("Ignoring restored hours %r: %s", last.state, err)

    async def async_set_value(self, value: str) -> None:
        try:
            self.coordinator.update_price_model(zone_cheap_hours=value)
        except InvalidDataError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_preference",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_request_refresh()

"""Manual stop switch for SzychTech EMS."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import SzychEmsConfigEntry
from .entity import SzychEmsEntity

PARALLEL_UPDATES = 0

MANUAL_STOP_DESCRIPTION = SwitchEntityDescription(
    key="manual_stop",
    translation_key="manual_stop",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ManualStopSwitch(entry.runtime_data, MANUAL_STOP_DESCRIPTION)])


class ManualStopSwitch(SzychEmsEntity, SwitchEntity, RestoreEntity):
    """On means the EMS is stopped: no command is sent and devices are handed
    back to their own logic. The state survives a restart, so an EMS the user
    stopped stays stopped until the user starts it again."""

    @property
    def is_on(self) -> bool:
        return self.coordinator.gate.stopped

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_ON:
            # Restored before any command can be processed (no refresh here).
            self.coordinator.set_stopped(True)

    # A stop must act immediately, so these use the direct refresh, not the
    # debounced request_refresh (which can postpone the update by seconds).
    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.set_stopped(True)
        await self.coordinator.async_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.set_stopped(False)
        await self.coordinator.async_refresh()

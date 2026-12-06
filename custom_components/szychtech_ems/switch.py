"""Switches of SzychTech EMS: manual stop and the use of RCE market prices."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_OFF, STATE_ON, EntityCategory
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
USE_RCE_DESCRIPTION = SwitchEntityDescription(
    key="use_rce",
    translation_key="use_rce",
    entity_category=EntityCategory.CONFIG,
)


EV_CHEAP_ONLY_DESCRIPTION = SwitchEntityDescription(
    key="ev_cheap_only",
    translation_key="ev_cheap_only",
    entity_category=EntityCategory.CONFIG,
)
NOTIFICATIONS_DESCRIPTION = SwitchEntityDescription(
    key="notifications",
    translation_key="notifications",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            ManualStopSwitch(coordinator, MANUAL_STOP_DESCRIPTION),
            UseRceSwitch(coordinator, USE_RCE_DESCRIPTION),
            EvCheapOnlySwitch(coordinator, EV_CHEAP_ONLY_DESCRIPTION),
            NotificationsSwitch(coordinator, NOTIFICATIONS_DESCRIPTION),
        ]
    )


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


class UseRceSwitch(SzychEmsEntity, SwitchEntity, RestoreEntity):
    """On means the EMS downloads the RCE market prices from PSE and uses them.

    Off by default and when off nothing is downloaded: it is the only feature
    that contacts the internet. The choice is restored after a restart.
    """

    @property
    def is_on(self) -> bool:
        return self.coordinator.rce_enabled

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_ON:
            self.coordinator.set_rce_enabled(True)  # first download after startup

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.set_rce_enabled(True)
        await self.coordinator.async_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.set_rce_enabled(False)
        await self.coordinator.async_refresh()


class EvCheapOnlySwitch(SzychEmsEntity, SwitchEntity, RestoreEntity):
    """On means the EMS recommends pausing EV charging while energy is dear and
    cheaper hours are coming (it needs market prices and never pauses a
    charger that PV surplus is running). Off by default; restored."""

    @property
    def is_on(self) -> bool:
        return self.coordinator.preferences.ev_cheap_only

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_ON:
            self.coordinator.update_preferences(ev_cheap_only=True)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.update_preferences(ev_cheap_only=True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.update_preferences(ev_cheap_only=False)
        await self.coordinator.async_request_refresh()


class NotificationsSwitch(SzychEmsEntity, SwitchEntity, RestoreEntity):
    """On means alerts also show up as persistent notifications in Home
    Assistant. The alert events are always sent, whatever this is set to, so
    automations keep working. On by default; restored."""

    @property
    def is_on(self) -> bool:
        return self.coordinator.alert_settings.notify

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in (STATE_ON, STATE_OFF):
            self.coordinator.update_alert_settings(notify=last.state == STATE_ON)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.update_alert_settings(notify=True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.update_alert_settings(notify=False)
        self.async_write_ha_state()

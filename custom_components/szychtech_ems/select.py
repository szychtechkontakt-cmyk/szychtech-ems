"""Strategy selection for SzychTech EMS."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import SzychEmsConfigEntry
from .engine.optimizer import Strategy
from .entity import SzychEmsEntity

PARALLEL_UPDATES = 0

STRATEGY_DESCRIPTION = SelectEntityDescription(
    key="strategy",
    translation_key="strategy",
    entity_category=EntityCategory.CONFIG,
    options=[strategy.value for strategy in Strategy],
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([StrategySelect(entry.runtime_data, STRATEGY_DESCRIPTION)])


class StrategySelect(SzychEmsEntity, SelectEntity, RestoreEntity):
    """Optimisation strategy; restored after a restart.

    Changing the strategy only changes recommendations. It never enables
    control of devices.
    """

    @property
    def current_option(self) -> str:
        return self.coordinator.preferences.strategy.value

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in {s.value for s in Strategy}:
            self.coordinator.update_preferences(strategy=Strategy(last.state))
            await self.coordinator.async_request_refresh()

    async def async_select_option(self, option: str) -> None:
        self.coordinator.update_preferences(strategy=Strategy(option))
        await self.coordinator.async_request_refresh()

"""Strategy and control mode selection for SzychTech EMS."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import SzychEmsConfigEntry
from .engine.control import ControlMode
from .engine.optimizer import Strategy
from .engine.prices import BuyMode, TariffMode
from .entity import SzychEmsEntity

PARALLEL_UPDATES = 0

STRATEGY_DESCRIPTION = SelectEntityDescription(
    key="strategy",
    translation_key="strategy",
    entity_category=EntityCategory.CONFIG,
    options=[strategy.value for strategy in Strategy],
)

# Real control is deliberately not offered: it needs a real device adapter and
# an explicit arming step, neither of which exists in this version.
SELECTABLE_MODES: tuple[ControlMode, ...] = (
    ControlMode.MONITORING,
    ControlMode.RECOMMENDATION,
    ControlMode.SIMULATED_CONTROL,
)
CONTROL_MODE_DESCRIPTION = SelectEntityDescription(
    key="control_mode",
    translation_key="control_mode",
    entity_category=EntityCategory.CONFIG,
    options=[mode.value for mode in SELECTABLE_MODES],
)


RCE_BUY_MODE_DESCRIPTION = SelectEntityDescription(
    key="rce_buy_mode",
    translation_key="rce_buy_mode",
    entity_category=EntityCategory.CONFIG,
    options=[mode.value for mode in BuyMode],
)
TARIFF_MODE_DESCRIPTION = SelectEntityDescription(
    key="tariff_mode",
    translation_key="tariff_mode",
    entity_category=EntityCategory.CONFIG,
    options=[mode.value for mode in TariffMode],
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            StrategySelect(coordinator, STRATEGY_DESCRIPTION),
            ControlModeSelect(coordinator, CONTROL_MODE_DESCRIPTION),
            RceBuyModeSelect(coordinator, RCE_BUY_MODE_DESCRIPTION),
            TariffModeSelect(coordinator, TARIFF_MODE_DESCRIPTION),
        ]
    )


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


class ControlModeSelect(SzychEmsEntity, SelectEntity, RestoreEntity):
    """How far the EMS may go: monitor, recommend or control a simulation.

    Restored after a restart, but only to a mode that cannot touch hardware
    (all selectable modes qualify). Real control is never restored: it is
    not selectable and, if ever added, must be armed again after every start.
    """

    @property
    def current_option(self) -> str:
        return self.coordinator.gate.mode.value

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in {m.value for m in SELECTABLE_MODES}:
            # No refresh here: the stop switch may not be restored yet, so
            # commands are processed only after every entity has its state
            # back (see async_setup_entry in __init__.py).
            self.coordinator.set_control_mode(ControlMode(last.state))

    async def async_select_option(self, option: str) -> None:
        self.coordinator.set_control_mode(ControlMode(option))
        # Not the debounced request_refresh: a mode change must take effect now.
        await self.coordinator.async_refresh()


class RceBuyModeSelect(SzychEmsEntity, SelectEntity, RestoreEntity):
    """How the purchase price is formed: a fixed tariff, or the RCE plus a
    markup (a dynamic tariff). Restored after a restart."""

    @property
    def current_option(self) -> str:
        return self.coordinator.price_model.buy_mode.value

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in {m.value for m in BuyMode}:
            self.coordinator.update_price_model(buy_mode=BuyMode(last.state))

    async def async_select_option(self, option: str) -> None:
        self.coordinator.update_price_model(buy_mode=BuyMode(option))
        await self.coordinator.async_request_refresh()


class TariffModeSelect(SzychEmsEntity, SelectEntity, RestoreEntity):
    """How the fixed purchase price varies over the day: one price, two zones
    (cheap and dear hours, like G12) or two zones with weekends cheap (G12w).
    Restored after a restart."""

    @property
    def current_option(self) -> str:
        return self.coordinator.price_model.tariff_mode.value

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in {m.value for m in TariffMode}:
            self.coordinator.update_price_model(tariff_mode=TariffMode(last.state))

    async def async_select_option(self, option: str) -> None:
        self.coordinator.update_price_model(tariff_mode=TariffMode(option))
        await self.coordinator.async_request_refresh()

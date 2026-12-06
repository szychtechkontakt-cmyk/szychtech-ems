"""Config flow and options flow for SzychTech EMS."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
    CONF_BASE_LOAD_KW,
    CONF_BATTERY_CAPACITY_KWH,
    CONF_BATTERY_EFFICIENCY,
    CONF_BATTERY_INITIAL_SOC,
    CONF_BATTERY_MAX_CHARGE_KW,
    CONF_BATTERY_MAX_DISCHARGE_KW,
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_MIN_SOC,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_EV_CHARGER_KW,
    CONF_EV_POWER_ENTITY,
    CONF_EXPORT_PRICE,
    CONF_EXPORT_PRICE_ENTITY,
    CONF_GRID_MAX_EXPORT_KW,
    CONF_GRID_MAX_IMPORT_KW,
    CONF_GRID_POWER_ENTITY,
    CONF_IMPORT_PRICE,
    CONF_IMPORT_PRICE_ENTITY,
    CONF_INVERT_BATTERY_SIGN,
    CONF_INVERT_GRID_SIGN,
    CONF_LOAD_POWER_ENTITY,
    CONF_PV_FORECAST_REMAINING_ENTITY,
    CONF_PV_FORECAST_TOMORROW_ENTITY,
    CONF_PV_PEAK_KW,
    CONF_PV_POWER_ENTITY,
    CONF_SOURCE_MODE,
    DEFAULT_NAME,
    DOMAIN,
    SIMULATION_DEFAULTS,
    SourceMode,
)
from .installation import INSTALLATION_DEFAULTS, validate_installation
from .sim_config import OPTIONAL_KEYS, simulation_config_from_options

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_NAME): TextSelector(),
        probatio.Required(CONF_SOURCE_MODE): SelectSelector(
            SelectSelectorConfig(
                options=[mode.value for mode in SourceMode],
                translation_key=CONF_SOURCE_MODE,
                mode=SelectSelectorMode.LIST,
            )
        ),
    }
)

USER_DEFAULTS: dict[str, Any] = {
    CONF_NAME: DEFAULT_NAME,
    CONF_SOURCE_MODE: SourceMode.SIMULATION.value,
}

ENTITY_KEYS = (
    CONF_PV_POWER_ENTITY,
    CONF_LOAD_POWER_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_EV_POWER_ENTITY,
    CONF_IMPORT_PRICE_ENTITY,
    CONF_EXPORT_PRICE_ENTITY,
    CONF_PV_FORECAST_REMAINING_ENTITY,
    CONF_PV_FORECAST_TOMORROW_ENTITY,
)


def _number(low: float, high: float, step: float, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=low,
            max=high,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


def _sensor(device_class: SensorDeviceClass | None = None) -> EntitySelector:
    if device_class is None:
        return EntitySelector(EntitySelectorConfig(domain="sensor"))
    return EntitySelector(
        EntitySelectorConfig(domain="sensor", device_class=device_class)
    )


def _battery_fields() -> dict[Any, Any]:
    return {
        probatio.Required(CONF_BATTERY_CAPACITY_KWH): _number(0, 1000, 0.1, "kWh"),
        probatio.Required(CONF_BATTERY_MIN_SOC): _number(0, 100, 1, "%"),
        probatio.Required(CONF_BATTERY_MAX_SOC): _number(0, 100, 1, "%"),
        probatio.Required(CONF_BATTERY_MAX_CHARGE_KW): _number(0.1, 500, 0.1, "kW"),
        probatio.Required(CONF_BATTERY_MAX_DISCHARGE_KW): _number(0.1, 500, 0.1, "kW"),
        probatio.Required(CONF_BATTERY_EFFICIENCY): _number(50, 100, 0.5, "%"),
        probatio.Optional(CONF_GRID_MAX_IMPORT_KW): _number(0, 1000, 0.1, "kW"),
        probatio.Optional(CONF_GRID_MAX_EXPORT_KW): _number(0, 1000, 0.1, "kW"),
    }


def simulation_schema(currency: str) -> probatio.Schema:
    """Form for the virtual installation, in user-friendly units."""
    price_unit = f"{currency}/kWh"
    return probatio.Schema(
        {
            probatio.Required(CONF_PV_PEAK_KW): _number(0, 1000, 0.1, "kW"),
            probatio.Required(CONF_BASE_LOAD_KW): _number(0, 100, 0.1, "kW"),
            probatio.Required(CONF_BATTERY_INITIAL_SOC): _number(0, 100, 1, "%"),
            **_battery_fields(),
            probatio.Required(CONF_EV_CHARGER_KW): _number(0, 350, 0.1, "kW"),
            probatio.Required(CONF_IMPORT_PRICE): _number(0, 100, 0.01, price_unit),
            probatio.Required(CONF_EXPORT_PRICE): _number(-100, 100, 0.01, price_unit),
        }
    )


ENTITIES_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_PV_POWER_ENTITY): _sensor(SensorDeviceClass.POWER),
        probatio.Required(CONF_LOAD_POWER_ENTITY): _sensor(SensorDeviceClass.POWER),
        probatio.Optional(CONF_GRID_POWER_ENTITY): _sensor(SensorDeviceClass.POWER),
        probatio.Optional(CONF_BATTERY_POWER_ENTITY): _sensor(SensorDeviceClass.POWER),
        probatio.Optional(CONF_BATTERY_SOC_ENTITY): _sensor(SensorDeviceClass.BATTERY),
        probatio.Optional(CONF_EV_POWER_ENTITY): _sensor(SensorDeviceClass.POWER),
        probatio.Optional(CONF_IMPORT_PRICE_ENTITY): _sensor(),
        probatio.Optional(CONF_EXPORT_PRICE_ENTITY): _sensor(),
        probatio.Optional(CONF_PV_FORECAST_REMAINING_ENTITY): _sensor(
            SensorDeviceClass.ENERGY
        ),
        probatio.Optional(CONF_PV_FORECAST_TOMORROW_ENTITY): _sensor(
            SensorDeviceClass.ENERGY
        ),
        probatio.Required(CONF_INVERT_GRID_SIGN): BooleanSelector(),
        probatio.Required(CONF_INVERT_BATTERY_SIGN): BooleanSelector(),
    }
)
ENTITIES_DEFAULTS: dict[str, Any] = {
    CONF_INVERT_GRID_SIGN: False,
    CONF_INVERT_BATTERY_SIGN: False,
}

INSTALLATION_SCHEMA = probatio.Schema(_battery_fields())
INSTALLATION_FORM_DEFAULTS: dict[str, Any] = {
    **INSTALLATION_DEFAULTS,
    CONF_GRID_MAX_IMPORT_KW: SIMULATION_DEFAULTS[CONF_GRID_MAX_IMPORT_KW],
}


def validate_simulation(options: dict[str, Any], currency: str) -> dict[str, str]:
    """Return form errors; empty if the options form a valid installation."""
    try:
        simulation_config_from_options(options, currency)
    except ValueError as err:
        _LOGGER.debug("Invalid simulation options: %s", err)
        return {"base": "invalid_simulation"}
    return {}


def _with_required_defaults(
    defaults: dict[str, Any], options: Mapping[str, Any]
) -> dict[str, Any]:
    """Prefill a form: stored options win; a cleared grid limit stays empty."""
    if not options:
        return dict(defaults)
    required = {k: v for k, v in defaults.items() if k not in OPTIONAL_KEYS}
    return {**required, **options}


def _entity_errors(user_input: dict[str, Any]) -> dict[str, str]:
    chosen = [user_input[key] for key in ENTITY_KEYS if user_input.get(key)]
    if len(chosen) != len(set(chosen)):
        return {"base": "duplicate_entity"}
    return {}


class SzychEmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI setup of a SzychTech EMS installation."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        self._user_data: dict[str, Any] = {}
        self._entities: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SzychEmsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the installation name and the data source."""
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not name:
                errors[CONF_NAME] = "invalid_name"
            else:
                self._async_abort_entries_match({CONF_NAME: name})
                self._user_data = {
                    CONF_NAME: name,
                    CONF_SOURCE_MODE: user_input[CONF_SOURCE_MODE],
                }
                if user_input[CONF_SOURCE_MODE] == SourceMode.SIMULATION:
                    return await self.async_step_simulation()
                return await self.async_step_entities()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input or USER_DEFAULTS
            ),
            errors=errors,
        )

    async def async_step_simulation(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Describe the virtual installation."""
        currency = self.hass.config.currency
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = validate_simulation(user_input, currency)
            if not errors:
                return self.async_create_entry(
                    title=self._user_data[CONF_NAME],
                    data=self._user_data,
                    options=user_input,
                )

        return self.async_show_form(
            step_id="simulation",
            data_schema=self.add_suggested_values_to_schema(
                simulation_schema(currency), user_input or SIMULATION_DEFAULTS
            ),
            errors=errors,
        )

    async def async_step_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the existing Home Assistant entities to read."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _entity_errors(user_input)
            if not errors:
                self._entities = user_input
                return await self.async_step_installation()

        return self.async_show_form(
            step_id="entities",
            data_schema=self.add_suggested_values_to_schema(
                ENTITIES_SCHEMA, user_input or ENTITIES_DEFAULTS
            ),
            errors=errors,
        )

    async def async_step_installation(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Battery parameters and grid limits of the real installation."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options = {**self._entities, **user_input}
            if error := validate_installation(options):
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title=self._user_data[CONF_NAME],
                    data=self._user_data,
                    options=options,
                )

        return self.async_show_form(
            step_id="installation",
            data_schema=self.add_suggested_values_to_schema(
                INSTALLATION_SCHEMA, user_input or INSTALLATION_FORM_DEFAULTS
            ),
            errors=errors,
        )


class SzychEmsOptionsFlow(OptionsFlow):
    """Change the parameters or data sources of an existing installation."""

    def __init__(self) -> None:
        self._entities: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self.config_entry.data[CONF_SOURCE_MODE] != SourceMode.SIMULATION:
            return await self.async_step_entities()

        currency = self.hass.config.currency
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = validate_simulation(user_input, currency)
            if not errors:
                return self.async_create_entry(data=user_input)

        suggested = user_input or _with_required_defaults(
            SIMULATION_DEFAULTS, self.config_entry.options
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                simulation_schema(currency), suggested
            ),
            errors=errors,
        )

    async def async_step_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _entity_errors(user_input)
            if not errors:
                self._entities = user_input
                return await self.async_step_installation()

        suggested = user_input or {**ENTITIES_DEFAULTS, **self.config_entry.options}
        return self.async_show_form(
            step_id="entities",
            data_schema=self.add_suggested_values_to_schema(ENTITIES_SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_installation(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            options = {**self._entities, **user_input}
            if error := validate_installation(options):
                errors["base"] = error
            else:
                return self.async_create_entry(data=options)

        suggested = user_input or _with_required_defaults(
            INSTALLATION_FORM_DEFAULTS, self.config_entry.options
        )
        return self.async_show_form(
            step_id="installation",
            data_schema=self.add_suggested_values_to_schema(
                INSTALLATION_SCHEMA, suggested
            ),
            errors=errors,
        )

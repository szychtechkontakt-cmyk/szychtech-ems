"""Config flow for SzychTech EMS."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import CONF_SOURCE_MODE, DEFAULT_NAME, DOMAIN, SourceMode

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

DEFAULTS: dict[str, Any] = {
    CONF_NAME: DEFAULT_NAME,
    CONF_SOURCE_MODE: SourceMode.SIMULATION.value,
}


class SzychEmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI setup of a SzychTech EMS installation."""

    VERSION = 1
    MINOR_VERSION = 1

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
                return self.async_create_entry(
                    title=name,
                    data={
                        CONF_NAME: name,
                        CONF_SOURCE_MODE: user_input[CONF_SOURCE_MODE],
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input or DEFAULTS
            ),
            errors=errors,
        )

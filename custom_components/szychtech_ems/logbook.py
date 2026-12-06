"""Describes the EMS events in the Home Assistant Logbook."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook.const import (
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .alerts import EVENT_ALERT, EVENT_RECOMMENDATION
from .const import DOMAIN


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[
        [str, str, Callable[[Event[Any]], dict[str, str]]], None
    ],
) -> None:
    """Describe the recommendation and alert events."""

    @callback
    def describe_recommendation(event: Event[Any]) -> dict[str, str]:
        data = event.data
        return {
            LOGBOOK_ENTRY_NAME: str(data.get("name", "SzychTech EMS")),
            LOGBOOK_ENTRY_MESSAGE: str(data.get("explanation", "")),
        }

    @callback
    def describe_alert(event: Event[Any]) -> dict[str, str]:
        data = event.data
        return {
            LOGBOOK_ENTRY_NAME: str(data.get("title", "SzychTech EMS")),
            LOGBOOK_ENTRY_MESSAGE: str(data.get("message", "")),
        }

    async_describe_event(DOMAIN, EVENT_RECOMMENDATION, describe_recommendation)
    async_describe_event(DOMAIN, EVENT_ALERT, describe_alert)

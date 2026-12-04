"""Data update coordinator for SzychTech EMS."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SOURCE_MODE,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    EmsStatus,
    OperatingMode,
    SourceMode,
)

_LOGGER = logging.getLogger(__name__)

type SzychEmsConfigEntry = ConfigEntry[EmsCoordinator]


@dataclass(frozen=True, slots=True)
class EmsDiagnosticData:
    """Snapshot of the EMS's own state, exposed as diagnostic sensors."""

    status: EmsStatus
    operating_mode: OperatingMode
    source_mode: SourceMode
    last_update: datetime
    update_count: int


class EmsCoordinator(DataUpdateCoordinator[EmsDiagnosticData]):
    """Periodically refreshes the EMS state.

    Stage 2 only reports the EMS's own diagnostics. Energy data from the
    simulator or Home Assistant entities is added in later stages.
    """

    config_entry: SzychEmsConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: SzychEmsConfigEntry,
        integration_version: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=DEFAULT_UPDATE_INTERVAL,
        )
        self.integration_version = integration_version
        self.source_mode = SourceMode(config_entry.data[CONF_SOURCE_MODE])
        self._update_count = 0

    async def _async_update_data(self) -> EmsDiagnosticData:
        self._update_count += 1
        return EmsDiagnosticData(
            status=EmsStatus.OK,
            # Safety: until stage 8 the EMS can only ever monitor.
            operating_mode=OperatingMode.MONITORING,
            source_mode=self.source_mode,
            last_update=dt_util.utcnow(),
            update_count=self._update_count,
        )

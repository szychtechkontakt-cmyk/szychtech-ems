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
from .engine.models import EnergySnapshot
from .engine.simulator import (
    EnergyTotals,
    PowerFlows,
    SimulationConfig,
    SimulationStatus,
    Simulator,
)
from .sim_config import simulation_config_from_options

_LOGGER = logging.getLogger(__name__)

type SzychEmsConfigEntry = ConfigEntry[EmsCoordinator]


@dataclass(frozen=True, slots=True)
class SimulationData:
    """State of the virtual installation after the latest update."""

    flows: PowerFlows
    totals: EnergyTotals
    soc_pct: float | None
    status: SimulationStatus
    snapshot: EnergySnapshot
    currency: str


@dataclass(frozen=True, slots=True)
class EmsData:
    """Everything the entities read, refreshed by the coordinator."""

    status: EmsStatus
    operating_mode: OperatingMode
    source_mode: SourceMode
    last_update: datetime
    update_count: int
    simulation: SimulationData | None = None


class EmsCoordinator(DataUpdateCoordinator[EmsData]):
    """Periodically refreshes the EMS state.

    In simulation mode it advances the virtual installation to "now"; the
    engine integrates the elapsed time in sub-steps, so the result does not
    depend on how often Home Assistant polls.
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
        self.currency = hass.config.currency
        self._update_count = 0
        self.simulator: Simulator | None = None
        if self.source_mode is SourceMode.SIMULATION:
            self.simulator = Simulator(
                simulation_config_from_options(config_entry.options, self.currency),
                dt_util.now(),
            )

    @property
    def simulation_config(self) -> SimulationConfig | None:
        return self.simulator.config if self.simulator else None

    async def _async_update_data(self) -> EmsData:
        self._update_count += 1
        now = dt_util.now()
        simulation = None
        if self.simulator is not None:
            self.simulator.advance(now)
            simulation = SimulationData(
                flows=self.simulator.flows,
                totals=self.simulator.totals,
                soc_pct=self.simulator.soc_pct,
                status=self.simulator.status,
                snapshot=self.simulator.snapshot(),
                currency=self.currency,
            )
        return EmsData(
            status=EmsStatus.OK,
            # Safety: until the control architecture exists the EMS can only
            # ever monitor.
            operating_mode=OperatingMode.MONITORING,
            source_mode=self.source_mode,
            last_update=dt_util.utcnow(),
            update_count=self._update_count,
            simulation=simulation,
        )

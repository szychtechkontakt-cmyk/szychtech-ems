"""Data update coordinator for SzychTech EMS."""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SOURCE_MODE,
    DEFAULT_CHEAP_PRICE,
    DEFAULT_EXPENSIVE_PRICE,
    DEFAULT_RESERVE_SOC,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    EmsStatus,
    OperatingMode,
    SourceMode,
)
from .engine.adapters.base import CommandKind
from .engine.control import CommandGate, ControlMode, GateReport, GateSettings
from .engine.ingest import IngestResult, RawState, build_snapshot
from .engine.models import BatterySpec, EnergySnapshot, GridLimits, Quantity
from .engine.optimizer import Optimizer, Plan, Preferences
from .engine.safety import SafetyReport, SafetyValidator
from .engine.simulator import (
    EnergyTotals,
    PowerFlows,
    SimulationConfig,
    SimulationStatus,
    Simulator,
)
from .installation import (
    battery_from_options,
    entity_sources,
    grid_from_options,
    inverted_quantities,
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
    snapshot: EnergySnapshot | None = None
    plan: Plan | None = None
    safety: SafetyReport | None = None
    control: GateReport | None = None  # what the command gate did with the plan
    # Entities mode: problems per quantity, e.g. {"pv_power": "unavailable"}.
    data_issues: dict[str, str] = dataclasses.field(default_factory=dict)


class EmsCoordinator(DataUpdateCoordinator[EmsData]):
    """Periodically refreshes the EMS state and recomputes the plan.

    In simulation mode it advances the virtual installation to "now"; the
    engine integrates the elapsed time in sub-steps, so the result does not
    depend on how often Home Assistant polls. Every update produces a plan
    and its safety report, which then passes the command gate. The gate starts
    in monitoring mode, is never armed, and no real device adapter exists yet,
    so nothing can reach hardware; in the simulated control mode commands
    only steer the virtual installation.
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
        self.preferences = Preferences(
            reserve_soc_pct=DEFAULT_RESERVE_SOC,
            cheap_price=DEFAULT_CHEAP_PRICE,
            expensive_price=DEFAULT_EXPENSIVE_PRICE,
        )
        self._update_count = 0
        # Safe state at every start: monitoring, not armed, not stopped.
        self.gate = CommandGate(
            mode=ControlMode.MONITORING,
            settings=GateSettings(max_data_age=self.preferences.max_data_age),
        )
        self.simulator: Simulator | None = None
        options = config_entry.options
        if self.source_mode is SourceMode.SIMULATION:
            self.simulator = Simulator(
                simulation_config_from_options(options, self.currency),
                dt_util.now(),
            )
            self.battery: BatterySpec | None = self.simulator.config.battery
            self.grid: GridLimits = self.simulator.config.grid
        else:
            self.battery = battery_from_options(options)
            self.grid = grid_from_options(options)
        self.entity_sources = entity_sources(options)
        self.inverted = inverted_quantities(options)

    @property
    def simulation_config(self) -> SimulationConfig | None:
        return self.simulator.config if self.simulator else None

    def _read_entities(
        self,
    ) -> tuple[EnergySnapshot, dict[Quantity, IngestResult]]:
        """Read the configured entities into a snapshot (entities mode)."""
        sources: dict[Quantity, RawState | None] = {}
        for quantity, entity_id in self.entity_sources.items():
            state = self.hass.states.get(entity_id)
            if state is None:
                sources[quantity] = None
                continue
            sources[quantity] = RawState(
                source=entity_id,
                state=state.state,
                unit=state.attributes.get(ATTR_UNIT_OF_MEASUREMENT),
                # last_reported moves on every report, even if the value is
                # unchanged; last_updated only when the value changes.
                updated_at=max(state.last_updated, state.last_reported),
            )
        return build_snapshot(dt_util.utcnow(), sources, inverted=self.inverted)

    def update_preferences(self, **changes: Any) -> None:
        """Change optimiser preferences; raises InvalidDataError if invalid."""
        self.preferences = dataclasses.replace(self.preferences, **changes)

    def set_control_mode(self, mode: ControlMode) -> None:
        """Choose how far the EMS may go. Real control is not available here:
        it needs a real device adapter, which this version does not provide."""
        if mode is ControlMode.REAL_CONTROL:
            raise ValueError("real control is not available in this version")
        self.gate.set_mode(mode)

    def set_stopped(self, stopped: bool) -> None:
        """Manual stop of the EMS (blocks every command, hands control back)."""
        if stopped:
            self.gate.stop()
        else:
            self.gate.resume()

    def _plan(self, snapshot: EnergySnapshot) -> tuple[Plan, SafetyReport]:
        optimizer = Optimizer(
            battery=self.battery, grid=self.grid, preferences=self.preferences
        )
        plan = optimizer.plan(snapshot)
        validator = SafetyValidator(
            battery=self.battery,
            grid=self.grid,
            max_data_age=self.preferences.max_data_age,
        )
        return plan, validator.validate(plan, snapshot)

    async def _async_update_data(self) -> EmsData:
        self._update_count += 1
        now = dt_util.now()
        simulation = None
        snapshot = None
        if self.simulator is not None:
            self.simulator.advance(now)
            snapshot = self.simulator.snapshot()
            simulation = SimulationData(
                flows=self.simulator.flows,
                totals=self.simulator.totals,
                soc_pct=self.simulator.soc_pct,
                status=self.simulator.status,
                snapshot=snapshot,
                currency=self.currency,
            )

        data_issues: dict[str, str] = {}
        if self.source_mode is SourceMode.HA_ENTITIES and self.entity_sources:
            snapshot, results = self._read_entities()
            data_issues = {
                quantity.value: result.issue.value
                for quantity, result in results.items()
                if result.issue is not None
            }
            if data_issues:
                _LOGGER.debug("Data source problems: %s", data_issues)

        plan = safety = None
        if snapshot is not None:
            plan, safety = self._plan(snapshot)

        # Every command passes the gate; it decides whether anything is sent.
        control = await self.gate.async_process(safety, snapshot, dt_util.utcnow())
        if self.simulator is not None:
            points = self.gate.simulated.set_points
            self.simulator.set_control(
                battery_setpoint_w=points.get(CommandKind.BATTERY_POWER),
                ev_limit_w=points.get(CommandKind.EV_LIMIT),
            )

        return EmsData(
            status=EmsStatus.DEGRADED if data_issues else EmsStatus.OK,
            operating_mode=OperatingMode(self.gate.mode.value),
            source_mode=self.source_mode,
            last_update=dt_util.utcnow(),
            update_count=self._update_count,
            simulation=simulation,
            snapshot=snapshot,
            plan=plan,
            safety=safety,
            control=control,
            data_issues=data_issues,
        )

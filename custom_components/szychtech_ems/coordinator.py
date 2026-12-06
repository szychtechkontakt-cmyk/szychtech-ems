"""Data update coordinator for SzychTech EMS."""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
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
from .engine.models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    Quantity,
    Reading,
    Tariff,
)
from .engine.optimizer import Optimizer, Plan, Preferences
from .engine.prices import (
    BuyMode,
    HourPrice,
    PriceModel,
    PriceOutlook,
    build_outlook,
    extreme_hours,
)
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
from .rce import RceFeed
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
class PriceStatus:
    """The market price feed (RCE) as the entities show it.

    ``state`` is one of: disabled (the user switched it off), no_data (nothing
    downloaded yet), error (nothing usable and the last attempt failed), stale
    (downloaded prices do not cover the present moment) or ok.
    """

    state: str
    rce_mwh: float | None = None
    buy: float | None = None  # per kWh, as the EMS would pay now
    sell: float | None = None  # per kWh, as the EMS would be credited now
    fetched_at: datetime | None = None
    curve_end: datetime | None = None
    error: str | None = None
    hourly: tuple[HourPrice, ...] = ()
    cheapest: tuple[HourPrice, ...] = ()
    priciest: tuple[HourPrice, ...] = ()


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
    prices: PriceStatus | None = None  # the market price feed (RCE)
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
        # Market prices (RCE). The feed is off until the user switches it on:
        # it is the only thing that talks to the internet.
        self.rce_enabled = False
        self.price_model = PriceModel()
        self.rce = RceFeed(hass)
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
        if self.simulator is not None:
            self.simulator.price_provider = self._market_tariff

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

    def update_price_model(self, **changes: Any) -> None:
        """Change how market prices become buy and sell prices; raises
        InvalidDataError if the values are not valid."""
        self.price_model = dataclasses.replace(self.price_model, **changes)

    def set_rce_enabled(self, enabled: bool) -> None:
        self.rce_enabled = enabled
        if not enabled:
            self.rce.clear()

    def _market_tariff(self, when: datetime, base: Tariff) -> Tariff | None:
        """Prices of the simulated installation from the RCE, if available."""
        curve = self.rce.curve if self.rce_enabled else None
        raw = curve.mwh_at(when.astimezone(UTC)) if curve is not None else None
        if raw is None:
            return None
        buy = self.price_model.buy(raw, base.import_per_kwh)
        if buy is None:
            return None
        return Tariff(
            import_per_kwh=buy,
            export_per_kwh=self.price_model.sell(raw),
            currency=base.currency,
        )

    def _apply_prices(
        self, snapshot: EnergySnapshot | None
    ) -> tuple[EnergySnapshot | None, PriceOutlook | None, PriceStatus]:
        """Market prices into the snapshot, plus the outlook for the optimiser."""
        if not self.rce_enabled:
            return snapshot, None, PriceStatus(state="disabled")
        curve = self.rce.curve
        if curve is None:
            state = "error" if self.rce.last_error else "no_data"
            return snapshot, None, PriceStatus(state=state, error=self.rce.last_error)

        now = dt_util.utcnow()
        fixed = (
            snapshot.fresh_value(Quantity.IMPORT_PRICE, self.preferences.max_data_age)
            if snapshot is not None
            else None
        )
        outlook = build_outlook(curve, self.price_model, now, fixed)
        hourly = tuple(curve.hourly(now, 36))
        cheapest, priciest = extreme_hours(hourly[:24], 3)
        status = PriceStatus(
            state="ok" if outlook is not None else "stale",
            rce_mwh=outlook.export_raw_mwh if outlook is not None else None,
            buy=outlook.import_now if outlook is not None else None,
            sell=outlook.export_now if outlook is not None else None,
            fetched_at=curve.fetched_at,
            curve_end=curve.end,
            error=self.rce.last_error,
            hourly=hourly,
            cheapest=tuple(cheapest),
            priciest=tuple(priciest),
        )
        if outlook is None or snapshot is None:
            return snapshot, outlook, status

        readings = dict(snapshot.readings)
        readings[Quantity.EXPORT_PRICE] = Reading(
            value=outlook.export_now, measured_at=snapshot.taken_at, source="rce"
        )
        if self.price_model.buy_mode is BuyMode.RCE_PLUS_MARKUP and outlook.import_now:
            readings[Quantity.IMPORT_PRICE] = Reading(
                value=outlook.import_now, measured_at=snapshot.taken_at, source="rce"
            )
        priced = EnergySnapshot(taken_at=snapshot.taken_at, readings=readings)
        return priced, outlook, status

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

    def _plan(
        self, snapshot: EnergySnapshot, outlook: PriceOutlook | None = None
    ) -> tuple[Plan, SafetyReport]:
        optimizer = Optimizer(
            battery=self.battery, grid=self.grid, preferences=self.preferences
        )
        plan = optimizer.plan(snapshot, outlook=outlook)
        validator = SafetyValidator(
            battery=self.battery,
            grid=self.grid,
            max_data_age=self.preferences.max_data_age,
        )
        return plan, validator.validate(plan, snapshot)

    async def _async_update_data(self) -> EmsData:
        self._update_count += 1
        now = dt_util.now()
        # Market prices first, so the simulated step already uses them.
        if self.rce_enabled:
            await self.rce.async_update(dt_util.utcnow(), now.date())
        else:
            self.rce.clear()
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

        snapshot, outlook, prices = self._apply_prices(snapshot)
        plan = safety = None
        if snapshot is not None:
            plan, safety = self._plan(snapshot, outlook)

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
            prices=prices,
            data_issues=data_issues,
        )

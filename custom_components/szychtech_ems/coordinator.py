"""Data update coordinator for SzychTech EMS."""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .alerts import AlertCenter, AlertSettings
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
from .engine.commissioning import CommissioningMonitor, CommissioningReport
from .engine.control import CommandGate, ControlMode, GateReport, GateSettings
from .engine.energy import EnergyAccumulator, powers_from_snapshot
from .engine.forecast import PvForecast, parse_energy_wh, simulated_pv_forecast
from .engine.ingest import IngestResult, RawState, build_snapshot
from .engine.models import (
    BatterySpec,
    EnergySnapshot,
    GridLimits,
    Quantity,
    Reading,
    Tariff,
)
from .engine.optimizer import Forecast, Optimizer, Plan, Preferences
from .engine.planner import HourInput
from .engine.prices import (
    BuyMode,
    HourPrice,
    PriceModel,
    PriceOutlook,
    build_outlook,
    extreme_hours,
)
from .engine.profiles import ev_charging_w, household_load_w, pv_clear_sky_w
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
    forecast_sources,
    grid_from_options,
    inverted_quantities,
)
from .planning import (
    LoadHistory,
    PlanningData,
    expected_load,
    forecast_pv,
    hour_starts,
    make_plan,
)
from .rce import RceFeed
from .sim_config import simulation_config_from_options

_LOGGER = logging.getLogger(__name__)

# A forecast sensor not updated for this long is not trusted.
FORECAST_MAX_AGE = timedelta(hours=6)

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
    # The best sale price of the local day after today, and its hour.
    tomorrow_peak_sell: float | None = None
    tomorrow_peak_hour: HourPrice | None = None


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
    forecast: PvForecast | None = None  # expected PV energy
    planning: PlanningData | None = None  # the hours ahead
    # Entities mode: energy counted from the power sensors, Wh by sensor key.
    energy_wh: dict[str, float] = dataclasses.field(default_factory=dict)
    # Entities mode: problems per quantity, e.g. {"pv_power": "unavailable"}.
    data_issues: dict[str, str] = dataclasses.field(default_factory=dict)
    # Entities mode: does the data from the real sensors make sense?
    commissioning: CommissioningReport | None = None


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
        # True once the saved settings are restored: nothing is logged or
        # alerted from the plan computed with the defaults.
        self.ready = False
        # Market prices (RCE). The feed is off until the user switches it on:
        # it is the only thing that talks to the internet.
        self.rce_enabled = False
        self.price_model = PriceModel()
        self.rce = RceFeed(hass)
        # Energy counted from power sensors (entities mode), alerts and the log.
        self.energy = EnergyAccumulator()
        # Entities mode: watches the live readings for faulty signs and units.
        self.commissioning = CommissioningMonitor()
        self.alert_settings = AlertSettings()
        self.alerts = AlertCenter(hass, config_entry.entry_id, config_entry.title)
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
        self.load_history = LoadHistory(
            hass,
            self.entity_sources.get(Quantity.LOAD_POWER)
            if self.source_mode is SourceMode.HA_ENTITIES
            else None,
        )
        self.forecast_sources = forecast_sources(options)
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

    def update_alert_settings(self, **changes: Any) -> None:
        """Change the alert settings; raises InvalidDataError if invalid."""
        self.alert_settings = dataclasses.replace(self.alert_settings, **changes)

    def _local_zone(self) -> Any:
        return dt_util.DEFAULT_TIME_ZONE

    def _market_tariff(self, when: datetime, base: Tariff) -> Tariff | None:
        """Prices of the simulated installation from the tariff zones and the
        RCE, where they apply; None keeps the configured tariff."""
        model = self.price_model
        local = when.astimezone(self._local_zone())
        fixed = model.fixed_price(base.import_per_kwh, local)
        curve = self.rce.curve if self.rce_enabled else None
        raw = curve.mwh_at(when.astimezone(UTC)) if curve is not None else None
        if raw is None:
            if fixed == base.import_per_kwh:
                return None
            return Tariff(
                import_per_kwh=fixed if fixed is not None else base.import_per_kwh,
                export_per_kwh=base.export_per_kwh,
                currency=base.currency,
            )
        buy = model.buy(raw, fixed)
        if buy is None:
            return None
        return Tariff(
            import_per_kwh=buy,
            export_per_kwh=model.sell(raw),
            currency=base.currency,
        )

    @staticmethod
    def _with_prices(
        snapshot: EnergySnapshot,
        *,
        import_price: float | None = None,
        export_price: float | None = None,
        source: str,
    ) -> EnergySnapshot:
        """The snapshot with its import and/or export price replaced."""
        readings = dict(snapshot.readings)
        if import_price is not None:
            readings[Quantity.IMPORT_PRICE] = Reading(
                value=import_price, measured_at=snapshot.taken_at, source=source
            )
        if export_price is not None:
            readings[Quantity.EXPORT_PRICE] = Reading(
                value=export_price, measured_at=snapshot.taken_at, source=source
            )
        return EnergySnapshot(taken_at=snapshot.taken_at, readings=readings)

    def _apply_prices(
        self, snapshot: EnergySnapshot | None
    ) -> tuple[EnergySnapshot | None, PriceOutlook | None, PriceStatus]:
        """Tariff zones and market prices into the snapshot, plus the outlook
        for the optimiser."""
        zone = self._local_zone()
        now = dt_util.utcnow()
        zone_now = self.price_model.zone_price(now.astimezone(zone))
        if snapshot is not None and zone_now is not None:
            snapshot = self._with_prices(
                snapshot, import_price=zone_now, source="tariff"
            )
        if not self.rce_enabled:
            return snapshot, None, PriceStatus(state="disabled")
        curve = self.rce.curve
        if curve is None:
            state = "error" if self.rce.last_error else "no_data"
            return snapshot, None, PriceStatus(state=state, error=self.rce.last_error)

        fixed = (
            snapshot.fresh_value(Quantity.IMPORT_PRICE, self.preferences.max_data_age)
            if snapshot is not None
            else None
        )
        outlook = build_outlook(curve, self.price_model, now, fixed, tz=zone)
        hourly = tuple(curve.hourly(now, 36))
        cheapest, priciest = extreme_hours(hourly[:24], 3)
        today = now.astimezone(zone).date()
        tomorrow = [h for h in hourly if h.start.astimezone(zone).date() > today]
        peak = max(tomorrow, key=lambda h: h.pln_per_mwh, default=None)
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
            tomorrow_peak_sell=(
                self.price_model.sell(peak.pln_per_mwh) if peak is not None else None
            ),
            tomorrow_peak_hour=peak,
        )
        if outlook is None or snapshot is None:
            return snapshot, outlook, status
        dynamic_buy = self.price_model.buy_mode is BuyMode.RCE_PLUS_MARKUP
        priced = self._with_prices(
            snapshot,
            export_price=outlook.export_now,
            import_price=outlook.import_now if dynamic_buy else None,
            source="rce",
        )
        return priced, outlook, status

    def _read_forecast(self) -> PvForecast | None:
        """Expected PV energy: from the model (simulation) or the user's forecast
        sensors (entities mode). Stale or unusable sensors give no forecast."""
        if self.simulator is not None:
            cfg = self.simulator.config
            return simulated_pv_forecast(
                dt_util.now(), cfg.pv_peak_w, cfg.sunrise_h, cfg.sunset_h
            )
        values: dict[str, float | None] = {}
        for name, entity_id in self.forecast_sources.items():
            state = self.hass.states.get(entity_id)
            values[name] = None
            if state is None:
                continue
            reported = max(state.last_updated, state.last_reported)
            if dt_util.utcnow() - reported > FORECAST_MAX_AGE:
                continue
            values[name] = parse_energy_wh(
                state.state, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            )
        if all(value is None for value in values.values()):
            return None
        return PvForecast(
            remaining_today_wh=values.get("remaining"),
            tomorrow_wh=values.get("tomorrow"),
            source=", ".join(self.forecast_sources.values()),
        )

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

    def _effective_preferences(self, outlook: PriceOutlook | None) -> Preferences:
        """The user's preferences, with the price thresholds taken from the
        tariff zones when those set the purchase price."""
        market_buy = (
            outlook is not None and self.price_model.buy_mode is BuyMode.RCE_PLUS_MARKUP
        )
        if self.battery is None or market_buy:
            return self.preferences
        thresholds = self.price_model.zone_thresholds(
            self.battery.charge_efficiency * self.battery.discharge_efficiency
        )
        if thresholds is None:
            return self.preferences
        cheap, expensive = thresholds
        return dataclasses.replace(
            self.preferences, cheap_price=cheap, expensive_price=expensive
        )

    def _expected_hours(
        self,
        raw: EnergySnapshot,
        forecast: PvForecast | None,
    ) -> tuple[list[HourInput], str]:
        """PV, consumption and prices of the coming hours. ``raw`` is the
        snapshot before tariff zones and market prices were put into it. Hours
        that cannot be known (no PV forecast, no price) are left out."""
        zone = self._local_zone()
        starts = hour_starts(dt_util.now())
        middles = [start + timedelta(minutes=30) for start in starts]
        curve = self.rce.curve if self.rce_enabled else None
        hours: list[HourInput] = []

        def outlook_at(when: datetime, fixed: float | None) -> PriceOutlook | None:
            if curve is None:
                return None
            return build_outlook(curve, self.price_model, when, fixed, tz=zone)

        if self.simulator is not None:
            cfg = self.simulator.config
            for start, middle in zip(starts, middles, strict=True):
                prices = self.simulator.prices_at(middle)
                hours.append(
                    HourInput(
                        start=start,
                        pv_w=pv_clear_sky_w(
                            middle, cfg.pv_peak_w, cfg.sunrise_h, cfg.sunset_h
                        ),
                        load_w=household_load_w(middle, cfg.base_load_w),
                        ev_w=ev_charging_w(middle, cfg.ev_charger_w, *cfg.ev_window_h),
                        import_price=prices.import_per_kwh,
                        export_price=prices.export_per_kwh,
                        outlook=outlook_at(middle, prices.import_per_kwh),
                    )
                )
            return hours, "simulation"

        age = self.preferences.max_data_age
        current_load = raw.fresh_value(Quantity.LOAD_POWER, age)
        if forecast is None or current_load is None:
            return [], "current"
        today = starts[0].date()
        pv = forecast_pv(
            self.hass,
            starts,
            {
                today: forecast.remaining_today_wh,
                today + timedelta(days=1): forecast.tomorrow_wh,
            },
        )
        loads, source = expected_load(
            starts[: len(pv)], self.load_history.profile, current_load
        )
        base_import = raw.fresh_value(Quantity.IMPORT_PRICE, age)
        base_export = raw.fresh_value(Quantity.EXPORT_PRICE, age) or 0.0
        for start, middle, pv_w, load_w in zip(
            starts, middles, pv, loads, strict=False
        ):
            fixed = self.price_model.fixed_price(base_import, middle.astimezone(zone))
            buy, sell = fixed, base_export
            mwh = curve.mwh_at(middle.astimezone(UTC)) if curve is not None else None
            if mwh is not None:
                buy = self.price_model.buy(mwh, fixed)
                sell = self.price_model.sell(mwh)
            if buy is None:
                break
            hours.append(
                HourInput(
                    start=start,
                    pv_w=pv_w,
                    load_w=load_w,
                    ev_w=0.0,
                    import_price=buy,
                    export_price=sell,
                    outlook=outlook_at(middle, fixed),
                )
            )
        return hours, source

    def _plan_ahead(
        self,
        raw: EnergySnapshot,
        snapshot: EnergySnapshot,
        forecast: PvForecast | None,
    ) -> PlanningData | None:
        hours, source = self._expected_hours(raw, forecast)
        if not hours:
            return None
        return make_plan(
            hours,
            preferences=self._effective_preferences(hours[0].outlook),
            battery=self.battery,
            grid=self.grid,
            soc_pct=snapshot.fresh_value(
                Quantity.BATTERY_SOC, self.preferences.max_data_age
            ),
            wear_per_kwh=self.price_model.cycle_cost_per_kwh,
            load_source=source,
        )

    def _plan(
        self,
        snapshot: EnergySnapshot,
        outlook: PriceOutlook | None = None,
        forecast: PvForecast | None = None,
        dear_deficit: float | None = None,
    ) -> tuple[Plan, SafetyReport]:
        optimizer = Optimizer(
            battery=self.battery,
            grid=self.grid,
            preferences=self._effective_preferences(outlook),
        )
        plan = optimizer.plan(
            snapshot,
            forecast=Forecast(
                pv_remaining_wh=forecast.remaining_today_wh if forecast else None,
                pv_tomorrow_wh=forecast.tomorrow_wh if forecast else None,
                dear_deficit_wh=dear_deficit,
            ),
            outlook=outlook,
        )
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

        # Energy counted from the power sensors, for the Energy panel.
        if self.source_mode is SourceMode.HA_ENTITIES and snapshot is not None:
            self.energy.add(
                snapshot.taken_at,
                powers_from_snapshot(snapshot, self.preferences.max_data_age),
            )

        commissioning = None
        if self.source_mode is SourceMode.HA_ENTITIES and snapshot is not None:
            max_age = self.preferences.max_data_age
            self.commissioning.add(snapshot, max_age)
            commissioning = self.commissioning.evaluate(
                snapshot,
                configured=frozenset(self.entity_sources),
                max_age=max_age,
                battery=self.battery,
                grid=self.grid,
            )

        raw = snapshot
        snapshot, outlook, prices = self._apply_prices(snapshot)
        forecast = self._read_forecast()
        plan = safety = planning = None
        if snapshot is not None and raw is not None:
            await self.load_history.async_update(dt_util.utcnow())
            planning = self._plan_ahead(raw, snapshot, forecast)
            plan, safety = self._plan(
                snapshot,
                outlook,
                forecast,
                planning.dear_deficit_wh if planning else None,
            )

        # Every command passes the gate; it decides whether anything is sent.
        control = await self.gate.async_process(safety, snapshot, dt_util.utcnow())
        if self.simulator is not None:
            points = self.gate.simulated.set_points
            self.simulator.set_control(
                battery_setpoint_w=points.get(CommandKind.BATTERY_POWER),
                ev_limit_w=points.get(CommandKind.EV_LIMIT),
            )

        data = EmsData(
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
            forecast=forecast,
            planning=planning,
            energy_wh=dict(self.energy.totals),
            data_issues=data_issues,
            commissioning=commissioning,
        )
        if self.ready:
            self.publish_events(data)
        return data

    def publish_events(self, data: EmsData) -> None:
        """The recommendation log and the alerts."""
        language = self.hass.config.language
        self.alerts.log_recommendation(data, language)
        self.alerts.process(data, self.alert_settings, data.last_update, language)

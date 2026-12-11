"""Sensors for SzychTech EMS: diagnostics and the simulated installation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .const import EmsStatus, OperatingMode, SourceMode
from .coordinator import EmsCoordinator, EmsData, SimulationData, SzychEmsConfigEntry
from .engine.commissioning import Verdict as CheckVerdict
from .engine.commissioning import explain_finding
from .engine.control import GateState
from .engine.models import Quantity
from .engine.optimizer import ActionKind
from .engine.prices import HourPrice
from .engine.reasons import ReasonCode
from .engine.safety import CheckedAction, SafetyReport, Verdict
from .engine.simulator import SimulationConfig, SimulationStatus
from .entity import SzychEmsEntity, SzychEmsSimulatedEntity
from .plan_sensors import plan_entities

# Coordinator-based entities do not poll on their own.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SzychEmsSensorEntityDescription(SensorEntityDescription):
    """Diagnostic sensor reading one value from the coordinator data."""

    value_fn: Callable[[EmsData], StateType | datetime]
    attr_fn: Callable[[EmsData], dict[str, Any]] | None = None


DIAGNOSTIC_SENSORS: tuple[SzychEmsSensorEntityDescription, ...] = (
    SzychEmsSensorEntityDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=[status.value for status in EmsStatus],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.status.value,
        attr_fn=lambda data: {"data_issues": dict(data.data_issues)},
    ),
    SzychEmsSensorEntityDescription(
        key="operating_mode",
        translation_key="operating_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.value for mode in OperatingMode],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.operating_mode.value,
    ),
    SzychEmsSensorEntityDescription(
        key="source_mode",
        translation_key="source_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.value for mode in SourceMode],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.source_mode.value,
    ),
    SzychEmsSensorEntityDescription(
        key="last_update",
        translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.last_update,
    ),
)


def _always(_config: SimulationConfig) -> bool:
    return True


def _has_battery(config: SimulationConfig) -> bool:
    return config.battery is not None


def _has_ev(config: SimulationConfig) -> bool:
    return config.ev_charger_w > 0


@dataclass(frozen=True, kw_only=True)
class SimulationSensorEntityDescription(SensorEntityDescription):
    """Sensor of the simulated installation."""

    value_fn: Callable[[SimulationData], StateType]
    exists_fn: Callable[[SimulationConfig], bool] = _always
    monetary: bool = False


def _power(
    key: str,
    value_fn: Callable[[SimulationData], float],
    exists_fn: Callable[[SimulationConfig], bool] = _always,
) -> SimulationSensorEntityDescription:
    return SimulationSensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda data: round(value_fn(data), 1),
        exists_fn=exists_fn,
    )


def _energy(
    key: str,
    value_fn: Callable[[SimulationData], float],
    exists_fn: Callable[[SimulationConfig], bool] = _always,
) -> SimulationSensorEntityDescription:
    return SimulationSensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda data: round(value_fn(data) / 1000, 4),
        exists_fn=exists_fn,
    )


def _money(
    key: str, value_fn: Callable[[SimulationData], float]
) -> SimulationSensorEntityDescription:
    return SimulationSensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        monetary=True,
        value_fn=lambda data: round(value_fn(data), 4),
    )


SIMULATION_SENSORS: tuple[SimulationSensorEntityDescription, ...] = (
    # Instantaneous power flows.
    _power("pv_power", lambda d: d.flows.pv_w),
    _power("load_power", lambda d: d.flows.load_w),
    _power("grid_power", lambda d: d.flows.grid_w),
    _power("grid_import_power", lambda d: d.flows.grid_import_w),
    _power("grid_export_power", lambda d: d.flows.grid_export_w),
    _power("battery_power", lambda d: d.flows.battery_w, exists_fn=_has_battery),
    _power(
        "battery_charge_power",
        lambda d: d.flows.battery_charge_w,
        exists_fn=_has_battery,
    ),
    _power(
        "battery_discharge_power",
        lambda d: d.flows.battery_discharge_w,
        exists_fn=_has_battery,
    ),
    _power("ev_power", lambda d: d.flows.ev_w, exists_fn=_has_ev),
    SimulationSensorEntityDescription(
        key="battery_soc",
        translation_key="battery_soc",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        exists_fn=_has_battery,
        value_fn=lambda d: round(d.soc_pct, 2) if d.soc_pct is not None else None,
    ),
    # Energy since the simulation started.
    _energy("pv_energy", lambda d: d.totals.pv_wh),
    _energy("load_energy", lambda d: d.totals.load_wh),
    _energy("grid_import_energy", lambda d: d.totals.grid_import_wh),
    _energy("grid_export_energy", lambda d: d.totals.grid_export_wh),
    _energy("self_consumed_pv_energy", lambda d: d.totals.self_consumed_pv_wh),
    _energy(
        "battery_charge_energy",
        lambda d: d.totals.battery_charge_wh,
        exists_fn=_has_battery,
    ),
    _energy(
        "battery_discharge_energy",
        lambda d: d.totals.battery_discharge_wh,
        exists_fn=_has_battery,
    ),
    _energy("battery_losses", lambda d: d.totals.losses_wh, exists_fn=_has_battery),
    _energy("ev_energy", lambda d: d.totals.ev_wh, exists_fn=_has_ev),
    # Money.
    _money("energy_cost", lambda d: d.totals.cost),
    _money("savings", lambda d: d.totals.savings),
    SimulationSensorEntityDescription(
        key="simulation_status",
        translation_key="simulation_status",
        device_class=SensorDeviceClass.ENUM,
        options=[status.value for status in SimulationStatus],
        value_fn=lambda d: d.status.value,
    ),
)


@dataclass(frozen=True, kw_only=True)
class FlowSensorDescription(SensorEntityDescription):
    """Normalised reading of one configured real sensor (entities mode)."""

    quantity: Quantity
    transform: Callable[[float], float] = float


def _flow_power(
    key: str, quantity: Quantity, transform: Callable[[float], float] = float
) -> FlowSensorDescription:
    return FlowSensorDescription(
        key=key,
        translation_key=key,
        quantity=quantity,
        transform=transform,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    )


# The same keys and names as the simulated sensors, so one dashboard fits both
# data sources. Values are in W with the engine's sign conventions, whatever
# units or signs the user's own sensors report.
FLOW_SENSORS: tuple[FlowSensorDescription, ...] = (
    _flow_power("pv_power", Quantity.PV_POWER),
    _flow_power("load_power", Quantity.LOAD_POWER),
    _flow_power("grid_power", Quantity.GRID_POWER),
    _flow_power("grid_import_power", Quantity.GRID_POWER, lambda v: max(v, 0.0)),
    _flow_power("grid_export_power", Quantity.GRID_POWER, lambda v: max(-v, 0.0)),
    _flow_power("battery_power", Quantity.BATTERY_POWER),
    _flow_power("battery_charge_power", Quantity.BATTERY_POWER, lambda v: max(v, 0.0)),
    _flow_power(
        "battery_discharge_power", Quantity.BATTERY_POWER, lambda v: max(-v, 0.0)
    ),
    _flow_power("ev_power", Quantity.EV_POWER),
    FlowSensorDescription(
        key="battery_soc",
        translation_key="battery_soc",
        quantity=Quantity.BATTERY_SOC,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
    ),
)

PRICE_STATES = ["disabled", "no_data", "error", "stale", "ok"]


def _local_hour(hour: HourPrice, now: datetime) -> str:
    """ "14:00", with "+1" when the hour belongs to a later local day."""
    local = dt_util.as_local(hour.start)
    later = local.date() > dt_util.as_local(now).date()
    return f"{local:%H:%M}" + ("+1" if later else "")


def _price_attributes(data: EmsData) -> dict[str, Any]:
    prices = data.prices
    if prices is None or prices.state in ("disabled", "no_data", "error"):
        return {}
    now = data.last_update
    return {
        "hourly": [
            {
                "start": dt_util.as_local(h.start).isoformat(),
                "pln_per_mwh": round(h.pln_per_mwh, 2),
            }
            for h in prices.hourly
        ],
        "cheapest_hours": [_local_hour(h, now) for h in prices.cheapest],
        "priciest_hours": [_local_hour(h, now) for h in prices.priciest],
    }


def _status_attributes(data: EmsData) -> dict[str, Any]:
    prices = data.prices
    if prices is None:
        return {}
    return {
        "fetched_at": prices.fetched_at.isoformat() if prices.fetched_at else None,
        "curve_end": prices.curve_end.isoformat() if prices.curve_end else None,
        "error": prices.error,
    }


def _price_value(data: EmsData, field: str, digits: int) -> float | None:
    prices = data.prices
    value = getattr(prices, field, None) if prices is not None else None
    return None if value is None else round(float(value), digits)


PRICE_SENSORS: tuple[SzychEmsSensorEntityDescription, ...] = (
    SzychEmsSensorEntityDescription(
        key="rce_price",
        translation_key="rce_price",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="PLN/MWh",
        suggested_display_precision=0,
        value_fn=lambda data: _price_value(data, "rce_mwh", 2),
        attr_fn=_price_attributes,
    ),
    SzychEmsSensorEntityDescription(
        key="rce_buy_price",
        translation_key="rce_buy_price",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="PLN/kWh",
        suggested_display_precision=2,
        value_fn=lambda data: _price_value(data, "buy", 4),
    ),
    SzychEmsSensorEntityDescription(
        key="rce_sell_price",
        translation_key="rce_sell_price",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="PLN/kWh",
        suggested_display_precision=2,
        value_fn=lambda data: _price_value(data, "sell", 4),
    ),
    SzychEmsSensorEntityDescription(
        key="rce_status",
        translation_key="rce_status",
        device_class=SensorDeviceClass.ENUM,
        options=PRICE_STATES,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.prices.state if data.prices else "disabled",
        attr_fn=_status_attributes,
    ),
)


def _forecast_kwh(data: EmsData, field: str) -> float | None:
    forecast = data.forecast
    value = getattr(forecast, field, None) if forecast is not None else None
    return None if value is None else round(float(value) / 1000.0, 3)


def _forecast_attributes(data: EmsData) -> dict[str, Any]:
    return {"source": data.forecast.source if data.forecast else None}


FORECAST_SENSORS: tuple[SzychEmsSensorEntityDescription, ...] = (
    SzychEmsSensorEntityDescription(
        key="pv_forecast_remaining",
        translation_key="pv_forecast_remaining",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=lambda data: _forecast_kwh(data, "remaining_today_wh"),
        attr_fn=_forecast_attributes,
    ),
    SzychEmsSensorEntityDescription(
        key="pv_forecast_tomorrow",
        translation_key="pv_forecast_tomorrow",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=lambda data: _forecast_kwh(data, "tomorrow_wh"),
        attr_fn=_forecast_attributes,
    ),
)

# Energy counted from the power sensors in entities mode: key and the power
# quantity that has to be configured for it to make sense.
ACCUMULATED_ENERGY: tuple[tuple[str, Quantity], ...] = (
    ("pv_energy", Quantity.PV_POWER),
    ("load_energy", Quantity.LOAD_POWER),
    ("grid_import_energy", Quantity.GRID_POWER),
    ("grid_export_energy", Quantity.GRID_POWER),
    ("battery_charge_energy", Quantity.BATTERY_POWER),
    ("battery_discharge_energy", Quantity.BATTERY_POWER),
    ("ev_energy", Quantity.EV_POWER),
)

NO_COMMAND = "no_command"

RECOMMENDATION_DESCRIPTION = SensorEntityDescription(
    key="recommendation",
    translation_key="recommendation",
    device_class=SensorDeviceClass.ENUM,
    options=[code.value for code in ReasonCode],
)
RECOMMENDED_BATTERY_POWER_DESCRIPTION = SensorEntityDescription(
    key="recommended_battery_power",
    translation_key="recommended_battery_power",
    device_class=SensorDeviceClass.POWER,
    state_class=SensorStateClass.MEASUREMENT,
    native_unit_of_measurement=UnitOfPower.WATT,
    suggested_display_precision=0,
)
SAFETY_DESCRIPTION = SensorEntityDescription(
    key="safety_check",
    translation_key="safety_check",
    device_class=SensorDeviceClass.ENUM,
    options=[*(verdict.value for verdict in Verdict), NO_COMMAND],
)

CONTROL_STATE_DESCRIPTION = SensorEntityDescription(
    key="control_state",
    translation_key="control_state",
    device_class=SensorDeviceClass.ENUM,
    options=[state.value for state in GateState],
)

# Worst verdict wins when several commands were checked.
_VERDICT_ORDER = (Verdict.REJECTED, Verdict.CLAMPED, Verdict.APPROVED)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SzychEmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for a config entry."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        SzychEmsSensor(coordinator, description)
        for description in (*DIAGNOSTIC_SENSORS, *PRICE_SENSORS)
    ]
    # The PV forecast: always in the simulation, otherwise if a sensor is set.
    if coordinator.simulator is not None or coordinator.forecast_sources:
        entities.extend(
            SzychEmsSensor(coordinator, description) for description in FORECAST_SENSORS
        )
    if coordinator.source_mode is SourceMode.HA_ENTITIES:
        entities.extend(
            AccumulatedEnergySensor(
                coordinator,
                SensorEntityDescription(
                    key=key,
                    translation_key=key,
                    device_class=SensorDeviceClass.ENERGY,
                    state_class=SensorStateClass.TOTAL_INCREASING,
                    native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                    suggested_display_precision=2,
                ),
            )
            for key, quantity in ACCUMULATED_ENERGY
            if quantity in coordinator.entity_sources
        )
    entities.extend(
        [
            RecommendationSensor(coordinator, RECOMMENDATION_DESCRIPTION),
            RecommendedBatteryPowerSensor(
                coordinator, RECOMMENDED_BATTERY_POWER_DESCRIPTION
            ),
            SafetyCheckSensor(coordinator, SAFETY_DESCRIPTION),
            ControlStateSensor(coordinator, CONTROL_STATE_DESCRIPTION),
        ]
    )
    if coordinator.source_mode is SourceMode.HA_ENTITIES:
        entities.append(
            InstallationCheckSensor(coordinator, INSTALLATION_CHECK_DESCRIPTION)
        )
        entities.extend(
            SzychEmsFlowSensor(coordinator, description)
            for description in FLOW_SENSORS
            if description.quantity in coordinator.entity_sources
        )
    # The plan ahead needs expected PV: the model or the user's forecast.
    if coordinator.simulator is not None or coordinator.forecast_sources:
        entities.extend(plan_entities(coordinator))
    config = coordinator.simulation_config
    if config is not None:
        entities.extend(
            SzychEmsSimulationSensor(coordinator, description)
            for description in SIMULATION_SENSORS
            if description.exists_fn(config)
        )
    async_add_entities(entities)


class SzychEmsSensor(SzychEmsEntity, SensorEntity):
    """A sensor of the EMS reading one value from the coordinator data."""

    entity_description: SzychEmsSensorEntityDescription
    # The price list is long and changes rarely: not worth a database row each time.
    _unrecorded_attributes = frozenset({"hourly"})

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attr_fn is None:
            return None
        return self.entity_description.attr_fn(self.coordinator.data)


class AccumulatedEnergySensor(SzychEmsEntity, SensorEntity, RestoreEntity):
    """Energy the EMS counted from the power sensors, for the Energy panel.

    Only ever grows; restored after a restart so the total carries on.
    """

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None:
            return
        try:
            kwh = float(last.state)
        except ValueError:
            return
        self.coordinator.energy.restore(self.entity_description.key, kwh * 1000.0)

    @property
    def native_value(self) -> float:
        watt_hours = self.coordinator.energy.totals.get(
            self.entity_description.key, 0.0
        )
        return round(watt_hours / 1000.0, 4)


class SzychEmsFlowSensor(SzychEmsEntity, SensorEntity):
    """A configured real sensor, normalised to W / % for dashboards.

    Unknown while the reading is missing or older than the data age limit,
    so a dead sensor is never shown as a current value.
    """

    entity_description: FlowSensorDescription

    @property
    def native_value(self) -> float | None:
        snapshot = self.coordinator.data.snapshot
        if snapshot is None:
            return None
        value = snapshot.fresh_value(
            self.entity_description.quantity,
            self.coordinator.preferences.max_data_age,
        )
        if value is None:
            return None
        return round(self.entity_description.transform(value), 1)


class SzychEmsSimulationSensor(SzychEmsSimulatedEntity, SensorEntity):
    """A sensor of the simulated installation."""

    entity_description: SimulationSensorEntityDescription

    def __init__(
        self,
        coordinator: EmsCoordinator,
        description: SimulationSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, description)
        if description.monetary:
            self._attr_native_unit_of_measurement = coordinator.currency

    @property
    def native_value(self) -> StateType:
        simulation = self.coordinator.data.simulation
        if simulation is None:
            return None
        return self.entity_description.value_fn(simulation)


INSTALLATION_CHECK_DESCRIPTION = SensorEntityDescription(
    key="installation_check",
    translation_key="installation_check",
    device_class=SensorDeviceClass.ENUM,
    options=[verdict.value for verdict in CheckVerdict],
)


class InstallationCheckSensor(SzychEmsEntity, SensorEntity):
    """Whether the data of the real sensors makes sense (signs, units, freezes).

    The state is the verdict; the attributes list what looks wrong, in words,
    and how many samples the verdict rests on.
    """

    @property
    def native_value(self) -> str | None:
        report = self.coordinator.data.commissioning
        return report.verdict.value if report is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        report = self.coordinator.data.commissioning
        if report is None:
            return {}
        language = self.hass.config.language if self.hass else "en"
        return {
            "samples": report.samples,
            "observed_minutes": round(report.span.total_seconds() / 60),
            "balance_mismatch_w": report.balance_mismatch_w,
            "findings": [
                {
                    "code": finding.code.value,
                    "severity": finding.severity.value,
                    "sensor": finding.subject,
                    "explanation": explain_finding(finding, language),
                }
                for finding in report.findings
            ],
        }


class _PlanSensor(SzychEmsEntity, SensorEntity):
    """Base for sensors describing the current plan (recommendations only)."""

    @property
    def _language(self) -> str:
        return self.hass.config.language if self.hass else "en"

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.plan is not None


class RecommendationSensor(_PlanSensor):
    """Main recommendation of the optimiser, with its explanation."""

    @property
    def native_value(self) -> str | None:
        plan = self.coordinator.data.plan
        if plan is None or plan.primary is None:
            return None
        return plan.primary.reason.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        plan = data.plan
        if plan is None:
            return {}
        language = self._language
        return {
            "explanation": plan.primary.explain(language) if plan.primary else None,
            "all_recommendations": [r.explain(language) for r in plan.recommendations],
            "strategy": plan.strategy.value,
            "data_ok": plan.data_ok,
            "battery_setpoint_w": plan.battery_setpoint_w,
            "ev_limit_w": plan.ev_limit_w,
            "based_on_simulation": data.simulation is not None,
            "executed": False,
        }


def _battery_action(report: SafetyReport | None) -> CheckedAction | None:
    if report is None:
        return None
    for action in report.actions:
        if action.recommendation.kind is ActionKind.BATTERY:
            return action
    return None


class ControlStateSensor(SzychEmsEntity, SensorEntity):
    """What the command gate is doing and what it did with the last commands."""

    @property
    def native_value(self) -> str | None:
        control = self.coordinator.data.control
        return control.state.value if control is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        control = self.coordinator.data.control
        if control is None:
            return {}
        language = self.hass.config.language if self.hass else "en"
        return {
            "mode": control.mode.value,
            "armed": control.armed,
            "stopped": control.stopped,
            "adapter": control.adapter,
            "failures": control.failures,
            "real_hardware_reachable": False,  # no real device adapter exists yet
            "commands": [
                {
                    "command": outcome.kind.value,
                    "requested_w": outcome.requested_w,
                    "approved_w": outcome.approved_w,
                    "sent": outcome.sent,
                    "explanation": outcome.explain(language),
                }
                for outcome in control.outcomes
            ],
        }


class RecommendedBatteryPowerSensor(_PlanSensor):
    """Battery power the EMS would use after the safety check (+ charge)."""

    @property
    def native_value(self) -> float | None:
        action = _battery_action(self.coordinator.data.safety)
        if action is None or action.approved_power_w is None:
            return None
        return round(action.approved_power_w, 1)


class SafetyCheckSensor(_PlanSensor):
    """Result of the independent safety check of the current plan."""

    @property
    def native_value(self) -> str | None:
        report = self.coordinator.data.safety
        if report is None:
            return None
        verdicts = {action.verdict for action in report.actions}
        for verdict in _VERDICT_ORDER:
            if verdict in verdicts:
                return verdict.value
        return NO_COMMAND

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        report = self.coordinator.data.safety
        if report is None:
            return {}
        language = self._language
        return {
            "checks": [
                {
                    "command": action.recommendation.kind.value,
                    "requested_w": action.recommendation.power_w,
                    "approved_w": action.approved_power_w,
                    "verdict": action.verdict.value,
                    "explanation": action.explain(language),
                }
                for action in report.actions
            ]
        }

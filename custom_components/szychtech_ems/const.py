"""Constants for the SzychTech EMS integration.

This module must stay free of Home Assistant imports, so repository tests can
check translations against these values without installing Home Assistant.
"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from typing import Final

DOMAIN: Final = "szychtech_ems"

DEFAULT_NAME: Final = "SzychTech EMS"
DEFAULT_UPDATE_INTERVAL: Final = timedelta(seconds=30)

MANUFACTURER: Final = "SzychTech"
MODEL: Final = "Energy Management System"

CONF_SOURCE_MODE: Final = "source_mode"

# Home Assistant entities used as data sources (config entry options).
CONF_PV_POWER_ENTITY: Final = "pv_power_entity"
CONF_LOAD_POWER_ENTITY: Final = "load_power_entity"
CONF_GRID_POWER_ENTITY: Final = "grid_power_entity"
CONF_BATTERY_POWER_ENTITY: Final = "battery_power_entity"
CONF_BATTERY_SOC_ENTITY: Final = "battery_soc_entity"
CONF_EV_POWER_ENTITY: Final = "ev_power_entity"
CONF_IMPORT_PRICE_ENTITY: Final = "import_price_entity"
CONF_EXPORT_PRICE_ENTITY: Final = "export_price_entity"
CONF_PV_FORECAST_REMAINING_ENTITY: Final = "pv_forecast_remaining_entity"
CONF_PV_FORECAST_TOMORROW_ENTITY: Final = "pv_forecast_tomorrow_entity"
CONF_INVERT_GRID_SIGN: Final = "invert_grid_sign"
CONF_INVERT_BATTERY_SIGN: Final = "invert_battery_sign"

# Optimiser preferences, adjustable live through number entities.
DEFAULT_RESERVE_SOC: Final = 30.0
DEFAULT_CHEAP_PRICE: Final = 0.60
DEFAULT_EXPENSIVE_PRICE: Final = 1.20

# Simulation parameters (config entry options), in user-friendly units.
CONF_PV_PEAK_KW: Final = "pv_peak_kw"
CONF_BASE_LOAD_KW: Final = "base_load_kw"
CONF_BATTERY_CAPACITY_KWH: Final = "battery_capacity_kwh"
CONF_BATTERY_INITIAL_SOC: Final = "battery_initial_soc"
CONF_BATTERY_MIN_SOC: Final = "battery_min_soc"
CONF_BATTERY_MAX_SOC: Final = "battery_max_soc"
CONF_BATTERY_MAX_CHARGE_KW: Final = "battery_max_charge_kw"
CONF_BATTERY_MAX_DISCHARGE_KW: Final = "battery_max_discharge_kw"
CONF_BATTERY_EFFICIENCY: Final = "battery_efficiency"
CONF_GRID_MAX_IMPORT_KW: Final = "grid_max_import_kw"
CONF_GRID_MAX_EXPORT_KW: Final = "grid_max_export_kw"
CONF_EV_CHARGER_KW: Final = "ev_charger_kw"
CONF_IMPORT_PRICE: Final = "import_price"
CONF_EXPORT_PRICE: Final = "export_price"

# A capacity or charger power of 0 means "not installed".
# Grid limits are optional; a missing key means "no limit".
SIMULATION_DEFAULTS: Final[dict[str, float]] = {
    CONF_PV_PEAK_KW: 6.0,
    CONF_BASE_LOAD_KW: 0.5,
    CONF_BATTERY_CAPACITY_KWH: 10.0,
    CONF_BATTERY_INITIAL_SOC: 50.0,
    CONF_BATTERY_MIN_SOC: 10.0,
    CONF_BATTERY_MAX_SOC: 95.0,
    CONF_BATTERY_MAX_CHARGE_KW: 5.0,
    CONF_BATTERY_MAX_DISCHARGE_KW: 5.0,
    CONF_BATTERY_EFFICIENCY: 95.0,
    CONF_GRID_MAX_IMPORT_KW: 11.0,
    CONF_EV_CHARGER_KW: 7.4,
    CONF_IMPORT_PRICE: 0.95,
    CONF_EXPORT_PRICE: 0.30,
}


class SourceMode(StrEnum):
    """Where the EMS takes its input data from."""

    SIMULATION = "simulation"
    HA_ENTITIES = "ha_entities"


class OperatingMode(StrEnum):
    """EMS operating modes, from the safest to the most powerful.

    The values match ``engine.control.ControlMode``, which does the work (a
    test keeps them in sync). MONITORING, RECOMMENDATION and SIMULATED_CONTROL
    can be selected. REAL_CONTROL exists only as a name: this version has no
    real device adapter, so it cannot be selected or armed, and when it is
    added it will need an explicit arming and is never restored after a Home
    Assistant restart.
    """

    MONITORING = "monitoring"
    RECOMMENDATION = "recommendation"
    SIMULATED_CONTROL = "simulated_control"
    REAL_CONTROL = "real_control"


class EmsStatus(StrEnum):
    """Overall health of the EMS."""

    OK = "ok"
    DEGRADED = "degraded"
    ERROR = "error"

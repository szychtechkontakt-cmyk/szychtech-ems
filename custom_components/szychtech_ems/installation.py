"""Installation parameters and data sources from config entry options.

Shared by the simulation and the Home Assistant entities mode. Options use
user-friendly units (kW, kWh, %); the engine uses W and Wh. No Home
Assistant imports, so the conversion is the same everywhere.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from .const import (
    CONF_BATTERY_CAPACITY_KWH,
    CONF_BATTERY_EFFICIENCY,
    CONF_BATTERY_MAX_CHARGE_KW,
    CONF_BATTERY_MAX_DISCHARGE_KW,
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_MIN_SOC,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_EV_POWER_ENTITY,
    CONF_EXPORT_PRICE_ENTITY,
    CONF_GRID_MAX_EXPORT_KW,
    CONF_GRID_MAX_IMPORT_KW,
    CONF_GRID_POWER_ENTITY,
    CONF_IMPORT_PRICE_ENTITY,
    CONF_INVERT_BATTERY_SIGN,
    CONF_INVERT_GRID_SIGN,
    CONF_LOAD_POWER_ENTITY,
    CONF_PV_FORECAST_REMAINING_ENTITY,
    CONF_PV_FORECAST_TOMORROW_ENTITY,
    CONF_PV_POWER_ENTITY,
    SIMULATION_DEFAULTS,
)
from .engine.models import BatterySpec, GridLimits, InvalidDataError, Quantity
from .engine.units import to_watt_hours, to_watts

ENTITY_OPTIONS: Final[dict[Quantity, str]] = {
    Quantity.PV_POWER: CONF_PV_POWER_ENTITY,
    Quantity.LOAD_POWER: CONF_LOAD_POWER_ENTITY,
    Quantity.GRID_POWER: CONF_GRID_POWER_ENTITY,
    Quantity.BATTERY_POWER: CONF_BATTERY_POWER_ENTITY,
    Quantity.BATTERY_SOC: CONF_BATTERY_SOC_ENTITY,
    Quantity.EV_POWER: CONF_EV_POWER_ENTITY,
    Quantity.IMPORT_PRICE: CONF_IMPORT_PRICE_ENTITY,
    Quantity.EXPORT_PRICE: CONF_EXPORT_PRICE_ENTITY,
}

INSTALLATION_DEFAULTS: Final[dict[str, float]] = {
    key: SIMULATION_DEFAULTS[key]
    for key in (
        CONF_BATTERY_CAPACITY_KWH,
        CONF_BATTERY_MIN_SOC,
        CONF_BATTERY_MAX_SOC,
        CONF_BATTERY_MAX_CHARGE_KW,
        CONF_BATTERY_MAX_DISCHARGE_KW,
        CONF_BATTERY_EFFICIENCY,
    )
}


def _number(options: Mapping[str, Any], key: str) -> float:
    return float(options.get(key, SIMULATION_DEFAULTS[key]))


def battery_from_options(options: Mapping[str, Any]) -> BatterySpec | None:
    """Battery parameters; None when the capacity is 0 (no battery)."""
    capacity_wh = to_watt_hours(_number(options, CONF_BATTERY_CAPACITY_KWH), "kWh")
    if capacity_wh <= 0:
        return None
    efficiency = _number(options, CONF_BATTERY_EFFICIENCY) / 100
    return BatterySpec(
        capacity_wh=capacity_wh,
        max_charge_w=to_watts(_number(options, CONF_BATTERY_MAX_CHARGE_KW), "kW"),
        max_discharge_w=to_watts(_number(options, CONF_BATTERY_MAX_DISCHARGE_KW), "kW"),
        charge_efficiency=efficiency,
        discharge_efficiency=efficiency,
        min_soc_pct=_number(options, CONF_BATTERY_MIN_SOC),
        max_soc_pct=_number(options, CONF_BATTERY_MAX_SOC),
    )


def grid_from_options(options: Mapping[str, Any]) -> GridLimits:
    """Grid limits; a missing (cleared) field means no limit."""
    max_import = options.get(CONF_GRID_MAX_IMPORT_KW)
    max_export = options.get(CONF_GRID_MAX_EXPORT_KW)
    return GridLimits(
        # 0 kW import makes no sense as a limit: treat it as "no limit".
        max_import_w=to_watts(float(max_import), "kW") if max_import else None,
        max_export_w=to_watts(float(max_export), "kW")
        if max_export is not None
        else None,
    )


def entity_sources(options: Mapping[str, Any]) -> dict[Quantity, str]:
    """Configured entity id per quantity (unconfigured ones are omitted)."""
    return {
        quantity: str(options[key])
        for quantity, key in ENTITY_OPTIONS.items()
        if options.get(key)
    }


def forecast_sources(options: Mapping[str, Any]) -> dict[str, str]:
    """Configured PV forecast sensors: "remaining" (energy still expected today)
    and "tomorrow" (energy expected tomorrow); unconfigured ones are omitted."""
    sources = {
        "remaining": options.get(CONF_PV_FORECAST_REMAINING_ENTITY),
        "tomorrow": options.get(CONF_PV_FORECAST_TOMORROW_ENTITY),
    }
    return {name: str(entity) for name, entity in sources.items() if entity}


def inverted_quantities(options: Mapping[str, Any]) -> frozenset[Quantity]:
    inverted = set()
    if options.get(CONF_INVERT_GRID_SIGN):
        inverted.add(Quantity.GRID_POWER)
    if options.get(CONF_INVERT_BATTERY_SIGN):
        inverted.add(Quantity.BATTERY_POWER)
    return frozenset(inverted)


def validate_installation(options: Mapping[str, Any]) -> str | None:
    """Return an error key for the installation form, or None if valid."""
    try:
        battery = battery_from_options(options)
        grid_from_options(options)
    except (InvalidDataError, ValueError):
        return "invalid_installation"
    if battery is None and options.get(CONF_BATTERY_SOC_ENTITY):
        return "battery_capacity_required"
    return None

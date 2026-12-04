"""Build the engine's SimulationConfig from config entry options.

Options use user-friendly units (kW, kWh, %); the engine uses W and Wh.
Missing options fall back to SIMULATION_DEFAULTS. No Home Assistant imports.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import (
    CONF_BASE_LOAD_KW,
    CONF_BATTERY_INITIAL_SOC,
    CONF_EV_CHARGER_KW,
    CONF_EXPORT_PRICE,
    CONF_GRID_MAX_EXPORT_KW,
    CONF_GRID_MAX_IMPORT_KW,
    CONF_IMPORT_PRICE,
    CONF_PV_PEAK_KW,
    SIMULATION_DEFAULTS,
)
from .engine.models import Tariff
from .engine.simulator import SimulationConfig
from .engine.units import to_watts
from .installation import battery_from_options, grid_from_options

OPTIONAL_KEYS = frozenset({CONF_GRID_MAX_IMPORT_KW, CONF_GRID_MAX_EXPORT_KW})


def _number(options: Mapping[str, Any], key: str) -> float:
    return float(options[key])


def simulation_config_from_options(
    options: Mapping[str, Any], currency: str
) -> SimulationConfig:
    """Return a validated SimulationConfig.

    Raises ValueError (InvalidDataError or UnitError) for invalid values.
    """
    if options:
        # A cleared optional field (grid limit) means "no limit", so its
        # default must not come back; only required fields get defaults.
        defaults = {
            key: value
            for key, value in SIMULATION_DEFAULTS.items()
            if key not in OPTIONAL_KEYS
        }
        opts: dict[str, Any] = {**defaults, **options}
    else:
        opts = dict(SIMULATION_DEFAULTS)

    return SimulationConfig(
        pv_peak_w=to_watts(_number(opts, CONF_PV_PEAK_KW), "kW"),
        base_load_w=to_watts(_number(opts, CONF_BASE_LOAD_KW), "kW"),
        battery=battery_from_options(opts),
        initial_soc_pct=_number(opts, CONF_BATTERY_INITIAL_SOC),
        grid=grid_from_options(opts),
        ev_charger_w=to_watts(_number(opts, CONF_EV_CHARGER_KW), "kW"),
        tariff=Tariff(
            import_per_kwh=_number(opts, CONF_IMPORT_PRICE),
            export_per_kwh=_number(opts, CONF_EXPORT_PRICE),
            currency=currency,
        ),
    )

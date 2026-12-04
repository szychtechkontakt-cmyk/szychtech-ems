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


class SourceMode(StrEnum):
    """Where the EMS takes its input data from."""

    SIMULATION = "simulation"
    HA_ENTITIES = "ha_entities"


class OperatingMode(StrEnum):
    """EMS operating modes, from the safest to the most powerful.

    Only MONITORING is used until the control architecture (stage 8) exists.
    REAL_CONTROL will require an explicit, separate activation and is never
    restored automatically after a Home Assistant restart.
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

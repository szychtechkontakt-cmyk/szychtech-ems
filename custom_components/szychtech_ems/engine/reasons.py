"""Human-readable explanations of engine decisions (English and Polish).

Every recommendation and every safety verdict carries a ``ReasonCode`` plus
parameters; ``explain`` renders it in the requested language. Keeping the
texts here (not in Home Assistant translation files) lets the engine explain
itself in tests, logs and diagnostics without Home Assistant.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Final


class ReasonCode(StrEnum):
    """Why the optimiser or the safety validator decided something."""

    # Optimiser
    CHARGE_FROM_PV_SURPLUS = "charge_from_pv_surplus"
    DISCHARGE_TO_COVER_LOAD = "discharge_to_cover_load"
    BATTERY_IDLE_BALANCED = "battery_idle_balanced"
    CHARGE_FROM_GRID_CHEAP = "charge_from_grid_cheap"
    DISCHARGE_EXPENSIVE = "discharge_expensive"
    HOLD_FOR_EXPENSIVE_HOURS = "hold_for_expensive_hours"
    HOLD_RESERVE = "hold_reserve"
    PV_SURPLUS_TO_EV = "pv_surplus_to_ev"
    LIMIT_EV_GRID = "limit_ev_grid"
    EXPORT_PV_SURPLUS = "export_pv_surplus"
    INSUFFICIENT_DATA = "insufficient_data"
    # Safety validator
    APPROVED = "approved"
    CLAMPED_TO_POWER_LIMIT = "clamped_to_power_limit"
    CLAMPED_TO_GRID_LIMIT = "clamped_to_grid_limit"
    REJECTED_SOC_LIMIT = "rejected_soc_limit"
    REJECTED_STALE_DATA = "rejected_stale_data"
    REJECTED_NO_BATTERY = "rejected_no_battery"


_TEXTS: Final[dict[str, dict[ReasonCode, str]]] = {
    "en": {
        ReasonCode.CHARGE_FROM_PV_SURPLUS: (
            "Charging the battery with {power:.0f} W from PV, because production "
            "exceeds consumption."
        ),
        ReasonCode.DISCHARGE_TO_COVER_LOAD: (
            "Discharging the battery with {power:.0f} W to cover consumption "
            "instead of buying from the grid."
        ),
        ReasonCode.BATTERY_IDLE_BALANCED: (
            "Battery idle: production and consumption are balanced."
        ),
        ReasonCode.CHARGE_FROM_GRID_CHEAP: (
            "Charging the battery with {power:.0f} W from the grid, because energy "
            "is cheap now ({price:.2f}/kWh) and PV will not fill the battery."
        ),
        ReasonCode.DISCHARGE_EXPENSIVE: (
            "Discharging the battery with {power:.0f} W, because energy from the "
            "grid is expensive now ({price:.2f}/kWh)."
        ),
        ReasonCode.HOLD_FOR_EXPENSIVE_HOURS: (
            "Keeping the battery charged for more expensive hours "
            "(now {price:.2f}/kWh)."
        ),
        ReasonCode.HOLD_RESERVE: (
            "Keeping the battery at or above the {reserve:.0f} % reserve for "
            "power outages."
        ),
        ReasonCode.PV_SURPLUS_TO_EV: (
            "Using {power:.0f} W of PV surplus for EV charging before the battery."
        ),
        ReasonCode.LIMIT_EV_GRID: (
            "Limiting EV charging to {power:.0f} W to stay within the "
            "{limit:.0f} W grid connection limit."
        ),
        ReasonCode.EXPORT_PV_SURPLUS: (
            "Exporting {power:.0f} W of PV surplus to the grid: the battery is "
            "full or charging at its maximum power."
        ),
        ReasonCode.INSUFFICIENT_DATA: (
            "No recommendation: data missing or out of date ({quantities})."
        ),
        ReasonCode.APPROVED: "Approved.",
        ReasonCode.CLAMPED_TO_POWER_LIMIT: (
            "Reduced to {power:.0f} W: the device power limit."
        ),
        ReasonCode.CLAMPED_TO_GRID_LIMIT: (
            "Reduced to {power:.0f} W: the grid connection limit."
        ),
        ReasonCode.REJECTED_SOC_LIMIT: (
            "Rejected: the battery charge ({soc:.0f} %) is at its limit."
        ),
        ReasonCode.REJECTED_STALE_DATA: (
            "Rejected: data missing or out of date ({quantities})."
        ),
        ReasonCode.REJECTED_NO_BATTERY: "Rejected: no battery is configured.",
    },
    "pl": {
        ReasonCode.CHARGE_FROM_PV_SURPLUS: (
            "Ładowanie baterii mocą {power:.0f} W z PV, ponieważ produkcja "
            "przewyższa zużycie."
        ),
        ReasonCode.DISCHARGE_TO_COVER_LOAD: (
            "Rozładowanie baterii mocą {power:.0f} W na potrzeby domu zamiast "
            "zakupu energii z sieci."
        ),
        ReasonCode.BATTERY_IDLE_BALANCED: (
            "Bateria w spoczynku: produkcja i zużycie są zrównoważone."
        ),
        ReasonCode.CHARGE_FROM_GRID_CHEAP: (
            "Ładowanie baterii mocą {power:.0f} W z sieci, ponieważ energia jest "
            "teraz tania ({price:.2f}/kWh), a PV nie naładuje baterii."
        ),
        ReasonCode.DISCHARGE_EXPENSIVE: (
            "Rozładowanie baterii mocą {power:.0f} W, ponieważ energia z sieci "
            "jest teraz droga ({price:.2f}/kWh)."
        ),
        ReasonCode.HOLD_FOR_EXPENSIVE_HOURS: (
            "Zachowanie energii w baterii na droższe godziny (teraz {price:.2f}/kWh)."
        ),
        ReasonCode.HOLD_RESERVE: (
            "Utrzymanie rezerwy baterii co najmniej {reserve:.0f} % na wypadek "
            "awarii zasilania."
        ),
        ReasonCode.PV_SURPLUS_TO_EV: (
            "Przekazanie {power:.0f} W nadwyżki PV do ładowania EV przed baterią."
        ),
        ReasonCode.LIMIT_EV_GRID: (
            "Ograniczenie ładowania EV do {power:.0f} W, aby nie przekroczyć "
            "limitu przyłącza {limit:.0f} W."
        ),
        ReasonCode.EXPORT_PV_SURPLUS: (
            "Oddawanie {power:.0f} W nadwyżki PV do sieci: bateria jest pełna "
            "albo ładuje się z maksymalną mocą."
        ),
        ReasonCode.INSUFFICIENT_DATA: (
            "Brak rekomendacji: brakujące lub nieaktualne dane ({quantities})."
        ),
        ReasonCode.APPROVED: "Zatwierdzone.",
        ReasonCode.CLAMPED_TO_POWER_LIMIT: (
            "Zmniejszone do {power:.0f} W: limit mocy urządzenia."
        ),
        ReasonCode.CLAMPED_TO_GRID_LIMIT: (
            "Zmniejszone do {power:.0f} W: limit mocy przyłącza."
        ),
        ReasonCode.REJECTED_SOC_LIMIT: (
            "Odrzucone: stan naładowania baterii ({soc:.0f} %) jest na granicy."
        ),
        ReasonCode.REJECTED_STALE_DATA: (
            "Odrzucone: brakujące lub nieaktualne dane ({quantities})."
        ),
        ReasonCode.REJECTED_NO_BATTERY: "Odrzucone: nie skonfigurowano baterii.",
    },
}

SUPPORTED_LANGUAGES: Final = frozenset(_TEXTS)


def explain(
    code: ReasonCode, params: Mapping[str, object], language: str = "en"
) -> str:
    """Render the explanation of ``code`` in ``language`` (falls back to en)."""
    lang = language.split("-")[0].lower()
    texts = _TEXTS.get(lang, _TEXTS["en"])
    return texts[code].format(**params)

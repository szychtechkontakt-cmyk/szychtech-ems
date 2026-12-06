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
    # Market strategy (prices from the RCE)
    SELL_PV_NOW = "sell_pv_now"
    STORE_FOR_LATER = "store_for_later"
    CHARGE_AVOID_EXPORT = "charge_avoid_export"
    EXPORT_AT_NEGATIVE_PRICE = "export_at_negative_price"
    SELL_FROM_BATTERY_PEAK = "sell_from_battery_peak"
    CHARGE_FROM_GRID_FOR_PEAK = "charge_from_grid_for_peak"
    PRICE_DATA_MISSING = "price_data_missing"
    PAUSE_EV_EXPENSIVE = "pause_ev_expensive"
    # Safety validator
    APPROVED = "approved"
    CLAMPED_TO_POWER_LIMIT = "clamped_to_power_limit"
    CLAMPED_TO_GRID_LIMIT = "clamped_to_grid_limit"
    REJECTED_SOC_LIMIT = "rejected_soc_limit"
    REJECTED_STALE_DATA = "rejected_stale_data"
    REJECTED_NO_BATTERY = "rejected_no_battery"
    CLAMPED_TO_INVERTER_LIMIT = "clamped_to_inverter_limit"
    # Command gate (control.py): what happened to an approved command
    NOT_SENT_MONITORING = "not_sent_monitoring"
    NOT_SENT_RECOMMENDATION = "not_sent_recommendation"
    SENT_SIMULATED = "sent_simulated"
    SENT = "sent"
    BLOCKED_STOPPED = "blocked_stopped"
    BLOCKED_NOT_ARMED = "blocked_not_armed"
    BLOCKED_NO_ADAPTER = "blocked_no_adapter"
    BLOCKED_COMM_FAILURE = "blocked_comm_failure"
    BLOCKED_STALE_DATA = "blocked_stale_data"
    SKIPPED_DUPLICATE = "skipped_duplicate"
    SKIPPED_RATE_LIMIT = "skipped_rate_limit"
    SEND_FAILED = "send_failed"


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
        ReasonCode.SELL_PV_NOW: (
            "Selling the PV surplus now at {price:.2f}/kWh: storing it would be "
            "worth only {later:.2f}/kWh later, too little to be worth it."
        ),
        ReasonCode.STORE_FOR_LATER: (
            "Storing {power:.0f} W of PV surplus: it will be worth "
            "{later:.2f}/kWh later, more than {price:.2f}/kWh for selling now."
        ),
        ReasonCode.CHARGE_AVOID_EXPORT: (
            "Charging the battery with {power:.0f} W from the PV surplus: the "
            "price of selling is not positive ({price:.2f}/kWh)."
        ),
        ReasonCode.EXPORT_AT_NEGATIVE_PRICE: (
            "Exporting PV surplus at a negative market price ({price:.2f}/kWh) "
            "because the battery is full: consider limiting PV production."
        ),
        ReasonCode.SELL_FROM_BATTERY_PEAK: (
            "Selling {power:.0f} W from the battery at {price:.2f}/kWh, close to "
            "the best price of the day ({peak:.2f}); refilling costs about "
            "{refill:.2f}/kWh."
        ),
        ReasonCode.CHARGE_FROM_GRID_FOR_PEAK: (
            "Charging the battery with {power:.0f} W from the grid at "
            "{price:.2f}/kWh, to use or sell it later at {later:.2f}/kWh."
        ),
        ReasonCode.PRICE_DATA_MISSING: (
            "No current market prices: acting like self-consumption."
        ),
        ReasonCode.PAUSE_EV_EXPENSIVE: (
            "Pausing EV charging: energy costs {price:.2f}/kWh now and "
            "{cheaper:.2f}/kWh is coming."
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
        ReasonCode.CLAMPED_TO_INVERTER_LIMIT: (
            "Reduced to {power:.0f} W: the inverter power limit."
        ),
        ReasonCode.NOT_SENT_MONITORING: "Monitoring only: nothing is sent.",
        ReasonCode.NOT_SENT_RECOMMENDATION: (
            "Recommendation only: you decide, nothing is sent to devices."
        ),
        ReasonCode.SENT_SIMULATED: (
            "Sent to the simulated device: {power:.0f} W (no real hardware)."
        ),
        ReasonCode.SENT: "Sent to the device: {power:.0f} W.",
        ReasonCode.BLOCKED_STOPPED: ("EMS stopped manually: no commands are sent."),
        ReasonCode.BLOCKED_NOT_ARMED: (
            "Real control is not armed: no commands are sent."
        ),
        ReasonCode.BLOCKED_NO_ADAPTER: (
            "No device adapter is configured: no commands are sent."
        ),
        ReasonCode.BLOCKED_COMM_FAILURE: (
            "Communication failed {failures} times in a row: commands are "
            "paused and the device keeps its own logic."
        ),
        ReasonCode.BLOCKED_STALE_DATA: (
            "Blocked: data missing or out of date ({quantities})."
        ),
        ReasonCode.SKIPPED_DUPLICATE: (
            "Not repeated: the device already has {power:.0f} W."
        ),
        ReasonCode.SKIPPED_RATE_LIMIT: (
            "Not sent: too soon after the previous command (wait {seconds:.0f} s)."
        ),
        ReasonCode.SEND_FAILED: "Sending failed: {error}.",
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
        ReasonCode.SELL_PV_NOW: (
            "Sprzedaż nadwyżki z PV teraz po {price:.2f}/kWh: zmagazynowana byłaby "
            "warta później tylko {later:.2f}/kWh, za mało, żeby się opłacało."
        ),
        ReasonCode.STORE_FOR_LATER: (
            "Magazynowanie {power:.0f} W nadwyżki z PV: później będzie warta "
            "{later:.2f}/kWh, więcej niż {price:.2f}/kWh za sprzedaż teraz."
        ),
        ReasonCode.CHARGE_AVOID_EXPORT: (
            "Ładowanie baterii mocą {power:.0f} W z nadwyżki PV: cena sprzedaży "
            "nie jest dodatnia ({price:.2f}/kWh)."
        ),
        ReasonCode.EXPORT_AT_NEGATIVE_PRICE: (
            "Oddawanie nadwyżki PV przy ujemnej cenie rynkowej ({price:.2f}/kWh), "
            "bo bateria jest pełna: rozważ ograniczenie produkcji PV."
        ),
        ReasonCode.SELL_FROM_BATTERY_PEAK: (
            "Sprzedaż {power:.0f} W z baterii po {price:.2f}/kWh, blisko najlepszej "
            "ceny doby ({peak:.2f}); uzupełnienie kosztuje około {refill:.2f}/kWh."
        ),
        ReasonCode.CHARGE_FROM_GRID_FOR_PEAK: (
            "Ładowanie baterii mocą {power:.0f} W z sieci po {price:.2f}/kWh, aby "
            "zużyć lub sprzedać później po {later:.2f}/kWh."
        ),
        ReasonCode.PRICE_DATA_MISSING: (
            "Brak aktualnych cen rynkowych: działanie jak przy autokonsumpcji."
        ),
        ReasonCode.PAUSE_EV_EXPENSIVE: (
            "Wstrzymanie ładowania EV: energia kosztuje teraz {price:.2f}/kWh, "
            "a wkrótce będzie {cheaper:.2f}/kWh."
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
        ReasonCode.CLAMPED_TO_INVERTER_LIMIT: (
            "Zmniejszone do {power:.0f} W: limit mocy falownika."
        ),
        ReasonCode.NOT_SENT_MONITORING: "Tylko monitorowanie: nic nie jest wysyłane.",
        ReasonCode.NOT_SENT_RECOMMENDATION: (
            "Tylko rekomendacja: decydujesz Ty, nic nie trafia do urządzeń."
        ),
        ReasonCode.SENT_SIMULATED: (
            "Wysłane do urządzenia symulowanego: {power:.0f} W (bez sprzętu)."
        ),
        ReasonCode.SENT: "Wysłane do urządzenia: {power:.0f} W.",
        ReasonCode.BLOCKED_STOPPED: (
            "EMS zatrzymany ręcznie: żadne komendy nie są wysyłane."
        ),
        ReasonCode.BLOCKED_NOT_ARMED: (
            "Rzeczywiste sterowanie nie jest uzbrojone: komendy nie są wysyłane."
        ),
        ReasonCode.BLOCKED_NO_ADAPTER: (
            "Brak skonfigurowanego adaptera urządzenia: komendy nie są wysyłane."
        ),
        ReasonCode.BLOCKED_COMM_FAILURE: (
            "Komunikacja zawiodła {failures} razy z rzędu: komendy wstrzymane, "
            "urządzenie działa według własnej logiki."
        ),
        ReasonCode.BLOCKED_STALE_DATA: (
            "Zablokowane: brakujące lub nieaktualne dane ({quantities})."
        ),
        ReasonCode.SKIPPED_DUPLICATE: (
            "Bez powtórzenia: urządzenie ma już ustawione {power:.0f} W."
        ),
        ReasonCode.SKIPPED_RATE_LIMIT: (
            "Niewysłane: za krótko od poprzedniej komendy (odczekaj {seconds:.0f} s)."
        ),
        ReasonCode.SEND_FAILED: "Wysyłanie nie powiodło się: {error}.",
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

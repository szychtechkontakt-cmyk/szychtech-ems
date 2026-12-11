"""Example Lovelace dashboard (energy flow tab) built from native HA cards.

Standard library only and no relative imports, so the same module is used by
the Home Assistant integration (``export_dashboard`` service), the developer
script ``scripts/make_dashboard.py`` and the unit tests.

The dashboard contains only built-in cards (picture-entity, tile with a trend
graph, gauge, history-graph, markdown, entities, heading). The energy flow
itself is the integration's image entity: a Sankey style SVG drawn on the
fly (see ``flow_svg.py``), so every caption scales with the picture and
nothing is clipped. The look follows szychtech.pl through the ``SzychTech``
theme (``themes/szychtech_ems.yaml``), which the view selects for itself.

Entity ids depend on the Home Assistant language, the installation name and
the installed devices; ``ids_from_registry`` maps them exactly from the entity
registry, so the dashboard references precisely the entities that exist.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Final

THEME_NAME: Final = "SzychTech"
LANGUAGES: Final = ("pl", "en")
DASHBOARD_FILENAME: Final = "szychtech_energy_flow.yaml"
# Width : height of the flow diagram (flow_svg.LANDSCAPE and flow_svg.PORTRAIT).
FLOW_ASPECT_RATIO: Final = "1000:700"
FLOW_ASPECT_RATIO_PORTRAIT: Final = "600:1000"
# Screen classes (viewport width). Phones get the tall diagram. On large
# screens the wide diagram takes two thirds of its section with the legend
# beside it, so that the whole picture fits the screen without scrolling; on
# medium screens it is full width with the legend below.
PHONE_MAX_WIDTH_PX: Final = 600
LARGE_MIN_WIDTH_PX: Final = 1100
PHONE_QUERY: Final = f"(max-width: {PHONE_MAX_WIDTH_PX}px)"
MEDIUM_QUERY: Final = (
    f"(min-width: {PHONE_MAX_WIDTH_PX + 1}px) and "
    f"(max-width: {LARGE_MIN_WIDTH_PX - 1}px)"
)
# The flow section spans this many view columns; its inner grid has 12 units per
# column. On large screens the wide diagram takes this share of the section
# and the legend the rest, beside it.
FLOW_SECTION_SPAN: Final = 3
# On large screens the wide diagram sits in a box of fixed height (grid rows of
# the sections view), chosen by the height of the window, and the picture
# scales to fit it. This is independent of how many columns the view has, so
# the whole diagram fits the screen without scrolling. Measured in a browser:
# a row plus its gap takes GRID_ROW_PX minus a gap of 8, and the diagram box
# starts TOP_OFFSET_PX below the top of the window (toolbar, section padding
# and heading). Windows lower than MIN_WINDOW_HEIGHT_PX are not supported.
# Pairs of (largest window height of the class in px or None, grid rows).
GRID_ROW_PX: Final = 64
GRID_GAP_PX: Final = 8
TOP_OFFSET_PX: Final = 115
MIN_WINDOW_HEIGHT_PX: Final = 600
HEIGHT_CLASSES: Final[tuple[tuple[int | None, int], ...]] = (
    (640, 7),
    (700, 8),
    (780, 9),
    (None, 10),
)

# Option names, kept in sync with const.py by tests/unit/test_dashboard.py.
OPT_BATTERY_CAPACITY: Final = "battery_capacity_kwh"
OPT_EV_CHARGER: Final = "ev_charger_kw"
OPT_FORECAST_ENTITIES: Final = (
    "pv_forecast_remaining_entity",
    "pv_forecast_tomorrow_entity",
)
OPT_ENTITY_TO_FLOW: Final[dict[str, tuple[str, ...]]] = {
    "pv_power_entity": ("pv_power",),
    "load_power_entity": ("load_power",),
    "grid_power_entity": ("grid_power", "grid_import_power", "grid_export_power"),
    "battery_power_entity": (
        "battery_power",
        "battery_charge_power",
        "battery_discharge_power",
    ),
    "battery_soc_entity": ("battery_soc",),
    "ev_power_entity": ("ev_power",),
}
# Defaults used when an option is missing (same as SIMULATION_DEFAULTS).
DEFAULT_BATTERY_KWH: Final = 10.0
DEFAULT_EV_KW: Final = 7.4

TEXTS: Final[dict[str, dict[str, str]]] = {
    "pl": {
        "title": "SzychTech EMS",
        "title_simulation": "SzychTech EMS (symulacja)",
        "view": "Przepływy energii",
        "tagline": "Magazynuj. Zarządzaj. Wykorzystuj.",
        "hero": (
            "Przepływy mocy na żywo, rekomendacje optymalizatora i oszczędności "
            "w jednym miejscu. EMS pracuje w trybie monitorowania: nie steruje "
            "żadnym urządzeniem."
        ),
        "flow": "Przepływ energii",
        "legend": (
            "Grubość wstęgi odpowiada mocy, a cząsteczki płyną od źródła do "
            "odbiorcy. **Autonomia domu** to część zużycia pokryta bez poboru z "
            "sieci, **autokonsumpcja PV** to część produkcji wykorzystana na "
            "miejscu."
        ),
        "now": "Najważniejsze wartości",
        "now_hint": "Moc chwilowa i wykres z ostatnich 24 godzin.",
        "pv": "Produkcja PV",
        "load": "Zużycie domu",
        "grid": "Sieć (+ pobór, - oddawanie)",
        "battery": "Magazyn (+ ładowanie, - rozładowanie)",
        "ev": "Ładowarka EV",
        "battery_soc": "Naładowanie magazynu",
        "recommendation": "Rekomendacja EMS",
        "no_recommendation": "Brak rekomendacji.",
        "strategy": "Strategia",
        "strategies_title": "Jak działają strategie",
        "strategies_hint": (
            "Strategię wybierasz w karcie rekomendacji. Każda tylko **zaleca**, "
            "co zrobić z magazynem i samochodem. Niezależnie od strategii EMS "
            "pilnuje limitów baterii i przyłącza, a opcja **Ładuj samochód tylko "
            "gdy tanio** (przy włączonym RCE) może zalecić przerwę w ładowaniu."
        ),
        "strategy_selected": "Wybrana teraz",
        "check_title": "Kontrola instalacji",
        "check_hint": (
            "EMS obserwuje odczyty z Twoich czujników i sprawdza, czy mają "
            "sens: czy bilans mocy się zgadza, czy znaki mocy sieci i "
            "baterii są dobre, czy żaden czujnik się nie zawiesił i czy "
            "jednostki są prawdziwe. Zielone **OK** oznacza, że można ufać "
            "rekomendacjom. Ocena potrzebuje kilkunastu minut danych, a "
            "najlepiej kilku godzin z produkcją PV i zużyciem."
        ),
        "check_state": "Wynik",
        "check_samples": "pomiarów",
        "check_minutes": "min obserwacji",
        "check_none": "Nic niepokojącego.",
        "plan_title": "Plan na najbliższe 24 godziny",
        "plan_hint": (
            "Szacunek: EMS odtwarza godzina po godzinie, co zrobiłby przy "
            "przewidywanej produkcji, zużyciu i cenach. Niczego nie wysyła. "
            "Bez prognozy PV plan nie powstaje."
        ),
        "plan_compare": "Porównanie strategii",
        "plan_cost": "Koszt (mniej to lepiej)",
        "plan_no_battery": "Bez magazynu",
        "plan_unknown": "Brak danych do porównania.",
        "d_title": "Kiedy włączyć urządzenia",
        "d_device": "Urządzenie",
        "d_start": "Start",
        "d_saving": "Taniej niż teraz",
        "d_boiler": "Bojler (2 kW, 3 h)",
        "d_washer": "Pralka (0,8 kW, 2 h)",
        "d_dishwasher": "Zmywarka (1,2 kW, 2 h)",
        "d_heat_pump": "Pompa ciepła (1,5 kW, 4 h)",
        "control_state": "Stan sterowania",
        "control_mode": "Tryb sterowania",
        "manual_stop": "Zatrzymaj EMS",
        "rec_type": "Rodzaj rekomendacji",
        "safety": "Kontrola bezpieczeństwa",
        "rec_power": "Zalecana moc magazynu",
        "howto_title": "Jak to czytać",
        "howto": (
            "**Rekomendacja** to propozycja optymalizatora wraz z uzasadnieniem. "
            "**Kontrola bezpieczeństwa** to niezależny walidator, który może "
            "zmniejszyć albo odrzucić każdą komendę. Dodatnia moc magazynu "
            "oznacza ładowanie, ujemna rozładowanie. **EMS tylko monitoruje i "
            "rekomenduje:** nic nie jest wysyłane do urządzeń. Tryb sterowania "
            "na symulacji działa wyłącznie na wirtualnej instalacji, a "
            "przełącznik **Zatrzymaj EMS** blokuje każde sterowanie."
        ),
        "settings": "Ustawienia optymalizacji",
        "reserve_off": "Rezerwa baterii nie jest teraz wymuszana",
        "reserve_on": "Rezerwa baterii jest wymuszana na symulacji.",
        "reserve_why_strategy": "Wybrana strategia nie używa rezerwy.",
        "reserve_why_stop": "Włączone jest Zatrzymaj EMS.",
        "reserve_why_mode": (
            "Tryb sterowania to nie Sterowanie symulowane, więc EMS tylko zaleca."
        ),
        "reserve_why_hardware": (
            "EMS nie steruje sprzętem: ustaw minimalny poziom w falowniku."
        ),
        "reserve_below": (
            "Bateria jest poniżej rezerwy. Sama rezerwa jej nie doładuje: zrobi "
            "to nadwyżka słońca albo opłacalny zakup prądu."
        ),
        "settings_zone_note": (
            "Przy taryfie strefowej progi **tania** i **droga** nie są używane: "
            "EMS bierze ceny stref z karty **Taryfa i koszty** (chyba że cena "
            "zakupu to RCE plus narzut)."
        ),
        "s_reserve": "Rezerwa baterii: nie schodź poniżej",
        "s_cheap": "Energia tania: ładuj z sieci poniżej ceny",
        "s_expensive": "Energia droga: rozładowuj powyżej ceny",
        "rce_title": "Ceny rynkowe (RCE)",
        "rce_hint": (
            "RCE to rynkowa cena energii z PSE. Po włączeniu EMS pobiera ją "
            "sam (ceny na jutro pojawiają się po 14:00) i w strategii "
            "**Ceny rynkowe (RCE)** decyduje, kiedy sprzedawać, magazynować "
            "albo kupować. To jedyna funkcja łącząca się z internetem."
        ),
        "rce_now": "Cena RCE teraz",
        "rce_buy": "Cena zakupu teraz",
        "rce_sell": "Cena sprzedaży teraz",
        "rce_status": "Status pobierania",
        "use_rce": "Używaj cen RCE",
        "rce_buy_mode": "Cena zakupu",
        "rce_best": "Najtańsze godziny",
        "rce_worst": "Najdroższe godziny",
        "rce_best_note": "(+1 oznacza jutro)",
        "rce_settings": "Ustawienia cen",
        "s_markup": "Narzut do ceny zakupu przy RCE plus narzut",
        "s_sell_factor": "Mnożnik ceny sprzedaży względem RCE",
        "s_spread": "Minimalna różnica cen, żeby coś się opłacało",
        "rce_history": "Cena RCE",
        "pv_forecast_today": "Prognoza PV: reszta dnia",
        "pv_forecast_tomorrow": "Prognoza PV: jutro",
        "tariff_title": "Taryfa i koszty",
        "t_tariff": "Taryfa (zmienność ceny zakupu w ciągu doby)",
        "t_zone_cheap": "Cena w strefie taniej",
        "t_zone_dear": "Cena w strefie drogiej",
        "t_zone_hours": "Godziny strefy taniej, na przykład 22-6,13-15",
        "t_cycle": "Koszt zużycia baterii (za kWh przepustowości)",
        "alerts_title": "Samochód i powiadomienia",
        "t_ev_cheap": "Ładuj samochód tylko gdy tanio",
        "t_notify": "Powiadomienia w Home Assistant",
        "t_alert_price": "Alert, gdy jutrzejsza cena sprzedaży osiągnie",
        "history": "Historia z 24 godzin",
        "power_history": "Moce",
        "energy": "Energia i oszczędności",
        "energy_hint": "Sumy od uruchomienia symulacji.",
        "energy_hint_real": (
            "Energia policzona przez EMS z Twoich czujników mocy od uruchomienia "
            "integracji. Sumy można dodać do panelu Energia."
        ),
        "e_pv_energy": "Energia z PV",
        "e_load_energy": "Zużyta w domu",
        "e_grid_import_energy": "Kupiona z sieci",
        "e_grid_export_energy": "Oddana do sieci",
        "e_self_consumed_pv_energy": "PV zużyte na miejscu",
        "e_battery_charge_energy": "Ładowanie magazynu",
        "e_battery_discharge_energy": "Rozładowanie magazynu",
        "e_battery_losses": "Straty magazynu",
        "e_ev_energy": "Ładowanie EV",
        "e_energy_cost": "Koszt energii",
        "e_savings": "Oszczędności",
        "e_simulation_status": "Status symulacji",
        "simulated_note": (
            "Wszystkie wartości są symulowane: system działa bez sprzętu."
        ),
    },
    "en": {
        "title": "SzychTech EMS",
        "title_simulation": "SzychTech EMS (simulation)",
        "view": "Energy flow",
        "tagline": "Store. Manage. Use.",
        "hero": (
            "Live power flows, optimiser recommendations and savings in one "
            "place. The EMS is in monitoring mode: it controls no device."
        ),
        "flow": "Energy flow",
        "legend": (
            "The ribbon thickness matches the power and particles move from the "
            "source to the consumer. **Home autonomy** is the share of "
            "consumption covered without drawing from the grid, **PV self-use** "
            "is the share of production used on site."
        ),
        "now": "Key values",
        "now_hint": "Current power and a graph of the last 24 hours.",
        "pv": "PV production",
        "load": "House consumption",
        "grid": "Grid (+ import, - export)",
        "battery": "Storage (+ charging, - discharging)",
        "ev": "EV charger",
        "battery_soc": "Storage charge",
        "recommendation": "EMS recommendation",
        "no_recommendation": "No recommendation.",
        "strategy": "Strategy",
        "strategies_title": "How the strategies work",
        "strategies_hint": (
            "Choose the strategy in the recommendation card. Each one only "
            "**recommends** what to do with the storage and the car. Whatever the "
            "strategy, the EMS respects battery and grid limits, and **Charge the "
            "car only when cheap** (with RCE on) may recommend a charging pause."
        ),
        "strategy_selected": "Selected now",
        "check_title": "Installation check",
        "check_hint": (
            "The EMS watches the readings of your sensors and checks that "
            "they make sense: that the power balance holds, that the grid "
            "and battery signs are right, that no sensor has frozen and "
            "that the units are real. A green **OK** means the "
            "recommendations can be trusted. The verdict needs a few "
            "minutes of data, ideally a few hours with PV production and "
            "consumption."
        ),
        "check_state": "Result",
        "check_samples": "samples",
        "check_minutes": "min observed",
        "check_none": "Nothing worrying.",
        "plan_title": "Plan for the next 24 hours",
        "plan_hint": (
            "An estimate: the EMS replays hour by hour what it would do with the "
            "expected production, consumption and prices. Nothing is sent. "
            "Without a PV forecast there is no plan."
        ),
        "plan_compare": "Strategy comparison",
        "plan_cost": "Cost (lower is better)",
        "plan_no_battery": "Without storage",
        "plan_unknown": "No data to compare.",
        "d_title": "When to run appliances",
        "d_device": "Appliance",
        "d_start": "Start",
        "d_saving": "Cheaper than now",
        "d_boiler": "Water heater (2 kW, 3 h)",
        "d_washer": "Washing machine (0.8 kW, 2 h)",
        "d_dishwasher": "Dishwasher (1.2 kW, 2 h)",
        "d_heat_pump": "Heat pump (1.5 kW, 4 h)",
        "control_state": "Control state",
        "control_mode": "Control mode",
        "manual_stop": "Stop EMS",
        "rec_type": "Recommendation type",
        "safety": "Safety check",
        "rec_power": "Recommended storage power",
        "howto_title": "How to read this",
        "howto": (
            "The **recommendation** is the optimiser's proposal with its "
            "reason. The **safety check** is an independent validator that may "
            "reduce or reject any command. Positive storage power means "
            "charging, negative discharging. **The EMS only monitors and "
            "recommends:** nothing is sent to devices. The simulated control "
            "mode only steers the virtual installation, and the **Stop EMS** "
            "switch blocks all control."
        ),
        "settings": "Optimisation settings",
        "reserve_off": "The battery reserve is not enforced now",
        "reserve_on": "The battery reserve is enforced in the simulation.",
        "reserve_why_strategy": "The selected strategy does not use the reserve.",
        "reserve_why_stop": "Stop EMS is on.",
        "reserve_why_mode": (
            "The control mode is not Simulated control, so the EMS only recommends."
        ),
        "reserve_why_hardware": (
            "The EMS controls no hardware: set the minimum level in the inverter."
        ),
        "reserve_below": (
            "The battery is below the reserve. The reserve does not recharge it: "
            "solar surplus or a profitable purchase will."
        ),
        "settings_zone_note": (
            "With a zone tariff the **cheap** and **expensive** thresholds are not "
            "used: the EMS takes the zone prices from **Tariff and costs** (unless "
            "the purchase price is RCE plus markup)."
        ),
        "s_reserve": "Battery reserve: do not go below",
        "s_cheap": "Cheap energy: charge from the grid below the price",
        "s_expensive": "Expensive energy: discharge above the price",
        "rce_title": "Market prices (RCE)",
        "rce_hint": (
            "RCE is the market energy price from PSE. When switched on the EMS "
            "downloads it itself (tomorrow's prices appear after 14:00) and, "
            "with the **Market prices (RCE)** strategy, decides when to sell, "
            "store or buy. It is the only feature that connects to the "
            "internet."
        ),
        "rce_now": "RCE price now",
        "rce_buy": "Purchase price now",
        "rce_sell": "Sale price now",
        "rce_status": "Download status",
        "use_rce": "Use RCE prices",
        "rce_buy_mode": "Purchase price",
        "rce_best": "Cheapest hours",
        "rce_worst": "Most expensive hours",
        "rce_best_note": "(+1 means tomorrow)",
        "rce_settings": "Price settings",
        "s_markup": "Markup on the purchase price in RCE plus markup mode",
        "s_sell_factor": "Factor of the sale price relative to the RCE",
        "s_spread": "Minimum price spread for anything to pay off",
        "rce_history": "RCE price",
        "pv_forecast_today": "PV forecast: rest of today",
        "pv_forecast_tomorrow": "PV forecast: tomorrow",
        "tariff_title": "Tariff and costs",
        "t_tariff": "Tariff (how the purchase price varies over the day)",
        "t_zone_cheap": "Cheap zone price",
        "t_zone_dear": "Dear zone price",
        "t_zone_hours": "Cheap zone hours, for example 22-6,13-15",
        "t_cycle": "Battery wear cost (per kWh of throughput)",
        "alerts_title": "Car and notifications",
        "t_ev_cheap": "Charge the car only when cheap",
        "t_notify": "Notifications in Home Assistant",
        "t_alert_price": "Alert when tomorrow's sale price reaches",
        "history": "24 hour history",
        "power_history": "Power",
        "energy": "Energy and savings",
        "energy_hint": "Totals since the simulation started.",
        "energy_hint_real": (
            "Energy counted by the EMS from your power sensors since the "
            "integration started. The totals can be added to the Energy panel."
        ),
        "e_pv_energy": "PV energy",
        "e_load_energy": "Used in the house",
        "e_grid_import_energy": "Bought from the grid",
        "e_grid_export_energy": "Sold to the grid",
        "e_self_consumed_pv_energy": "PV used on site",
        "e_battery_charge_energy": "Storage charging",
        "e_battery_discharge_energy": "Storage discharging",
        "e_battery_losses": "Storage losses",
        "e_ev_energy": "EV charging",
        "e_energy_cost": "Energy cost",
        "e_savings": "Savings",
        "e_simulation_status": "Simulation status",
        "simulated_note": "All values are simulated: the system runs without hardware.",
    },
}


# How each strategy decides, in the order of the select entity. The texts follow
# engine/optimizer.py and engine/market.py: change them together.
STRATEGY_TEXTS: Final[dict[str, dict[str, tuple[str, str]]]] = {
    "pl": {
        "self_consumption": (
            "Maksymalna autokonsumpcja",
            "Cel: zużyć jak najwięcej własnego prądu. Ceny nie mają znaczenia.\n\n"
            "- Nadwyżka z PV ładuje magazyn, a gdy jest pełny, idzie do sieci.\n"
            "- Gdy PV nie wystarcza, magazyn zasila dom i samochód.\n"
            "- Rozładowanie do minimalnego poziomu z konfiguracji (rezerwa "
            "tu nie działa).",
        ),
        "cost": (
            "Minimalizacja kosztów",
            "Cel: kupować tanio, a magazyn zużywać, gdy prąd jest drogi.\n\n"
            "- Cena nie wyższa niż próg **tania**: ładuj magazyn z sieci.\n"
            "- Cena nie niższa niż próg **droga**: magazyn zasila dom.\n"
            "- Cena pomiędzy i brakuje PV: magazyn czeka na drogie godziny.\n"
            "- Nadwyżka PV poza tanimi godzinami ładuje magazyn.\n"
            "- W dzień, gdy słońce daje nadwyżkę i prognoza wystarczy na "
            "napełnienie magazynu, nie kupuje.\n"
            "- Rezerwa tu nie działa.\n\n"
            "**Taryfa strefowa:** progami są same ceny stref, nie musisz ich "
            "ustawiać. Ładowanie z sieci tylko wtedy, gdy różnica stref pokrywa "
            "straty i zużycie baterii.",
        ),
        "ev_priority": (
            "Priorytet ładowania EV",
            "Cel: nadwyżka słońca idzie najpierw do samochodu.\n\n"
            "- PV zasila dom, potem samochód, a dopiero reszta ładuje magazyn.\n"
            "- Magazyn zasila tylko dom, nigdy samochód.\n"
            "- Ceny nie mają znaczenia.",
        ),
        "reserve": (
            "Ochrona rezerwy baterii",
            "Cel: mieć zapas na przerwę w dostawie prądu.\n\n"
            "- Działa jak autokonsumpcja.\n"
            "- Magazyn nie schodzi poniżej ustawionej **rezerwy** (domyślnie "
            "30 %).\n"
            "- Ceny nie mają znaczenia.",
        ),
        "balanced": (
            "Tryb zrównoważony",
            "Cel: oszczędzać i jednocześnie mieć zapas.\n\n"
            "- Zasady jak w minimalizacji kosztów (progi **tania** i "
            "**droga**).\n"
            "- Magazyn nie schodzi poniżej **rezerwy**.",
        ),
        "market": (
            "Ceny rynkowe (RCE)",
            "Cel: sprzedawać drogo, kupować tanio. Wymaga włączonego **Używaj "
            "cen RCE**, bez cen działa jak autokonsumpcja.\n\n"
            "- Sprzedaż z magazynu, gdy cena jest bliska najlepszej z 24 godzin "
            "i później da się go tanio uzupełnić.\n"
            "- Nadwyżka PV: magazynuj, jeśli później będzie warta więcej, "
            "inaczej sprzedaj teraz.\n"
            "- Cena zero lub ujemna: ładuj zamiast oddawać.\n"
            "- Ładowanie z sieci, gdy jest tanio i to się opłaci, chyba że "
            "prognoza mówi, że słońce samo napełni magazyn.\n"
            "- Brakuje PV, a będzie dużo drożej: magazyn czeka.\n"
            "- Uwzględnia sprawność, **minimalną różnicę cen**, koszt zużycia "
            "baterii i **rezerwę**.",
        ),
    },
    "en": {
        "self_consumption": (
            "Maximise self-consumption",
            "Goal: use as much of your own energy as possible. Prices do not "
            "matter.\n\n"
            "- PV surplus charges the storage, then goes to the grid.\n"
            "- When PV is not enough, the storage supplies the house and car.\n"
            "- Discharges down to the configured minimum (no reserve).",
        ),
        "cost": (
            "Minimise cost",
            "Goal: buy cheap and use the storage when energy is dear.\n\n"
            "- Price at or below **cheap**: charge from the grid.\n"
            "- Price at or above **expensive**: the storage supplies the house.\n"
            "- In between with too little PV: the storage waits.\n"
            "- PV surplus outside cheap hours charges the storage.\n"
            "- By day, with a surplus now and a forecast that fills the storage, "
            "it does not buy.\n"
            "- No reserve.\n\n"
            "**Zone tariff:** the zone prices are the thresholds, nothing to set. "
            "Charges from the grid only when the difference pays for losses and "
            "battery wear.",
        ),
        "ev_priority": (
            "EV charging priority",
            "Goal: solar surplus goes to the car first.\n\n"
            "- PV supplies the house, then the car, the rest the storage.\n"
            "- The storage supplies the house only, never the car.\n"
            "- Prices do not matter.",
        ),
        "reserve": (
            "Protect the battery reserve",
            "Goal: keep energy for a power cut.\n\n"
            "- Works like self-consumption.\n"
            "- Never discharges below the **reserve** (default 30 %).\n"
            "- Prices do not matter.",
        ),
        "balanced": (
            "Balanced",
            "Goal: save money and keep a reserve.\n\n"
            "- Rules of minimise cost (**cheap** and **expensive** thresholds).\n"
            "- Never discharges below the **reserve**.",
        ),
        "market": (
            "Market prices (RCE)",
            "Goal: sell dear, buy cheap. Needs **Use RCE prices**; without "
            "prices it works like self-consumption.\n\n"
            "- Sells from the storage near the best price of 24 hours when it "
            "can be refilled cheaply later.\n"
            "- PV surplus: store it if worth more later, else sell now.\n"
            "- Price zero or negative: charge instead of exporting.\n"
            "- Charges from the grid when cheap and it pays off, unless the "
            "forecast says the sun will fill the storage.\n"
            "- Too little PV and much dearer hours ahead: the storage waits.\n"
            "- Counts efficiency, **minimum spread**, battery wear and the "
            "**reserve**.",
        ),
    },
}


def strategy_section(entity: str, language: str) -> dict[str, Any]:
    """One card per strategy; the selected one is marked."""
    t = TEXTS[language]
    cards: list[dict[str, Any]] = [
        _heading(t["strategies_title"], "mdi:strategy"),
        _full({"type": "markdown", "content": t["strategies_hint"]}),
    ]
    for key, (name, description) in STRATEGY_TEXTS[language].items():
        content = (
            f"### {name}\n"
            f"{{% if is_state('{entity}', '{key}') %}}"
            f"**✅ {t['strategy_selected']}**"
            "{% endif %}\n\n"
            f"{description}"
        )
        cards.append(
            {
                "type": "markdown",
                "content": content,
                "grid_options": {"columns": 12},
            }
        )
    return {"type": "grid", "column_span": 4, "cards": cards}


# Strategies that do not keep the outage reserve (see Optimizer._floor_soc).
NO_RESERVE_STRATEGIES: Final = ("self_consumption", "cost", "ev_priority")


def reserve_status(
    e: Mapping[str, str], t: Mapping[str, str], simulation: bool
) -> dict[str, Any]:
    """Card saying whether the reserve is enforced now, and if not, why."""
    lines = ["{% set why = [] %}"]

    def reason(condition: str, text: str) -> None:
        lines.append(
            f"{{% if {condition} %}}{{% set why = why + ['{t[text]}'] %}}{{% endif %}}"
        )

    strategies = ", ".join(f"'{s}'" for s in NO_RESERVE_STRATEGIES)
    reason(f"states('{e['strategy']}') in [{strategies}]", "reserve_why_strategy")
    if not simulation:
        reason("true", "reserve_why_hardware")
    else:
        if "manual_stop" in e:
            reason(f"is_state('{e['manual_stop']}', 'on')", "reserve_why_stop")
        if "control_mode" in e:
            reason(
                f"not is_state('{e['control_mode']}', 'simulated_control')",
                "reserve_why_mode",
            )
    # Without the simulation there is always a reason, so no "enforced" text.
    enforced = (
        f'{{% else %}}<ha-alert alert-type="success">{t["reserve_on"]}</ha-alert>'
        if simulation
        else ""
    )
    lines.append(
        "{% if why %}"
        f'<ha-alert alert-type="warning" title="{t["reserve_off"]}">'
        f"{{{{ why | join(' ') }}}}</ha-alert>{enforced}{{% endif %}}"
    )
    if "battery_soc" in e:
        lines.append(
            f"{{% if states('{e['battery_soc']}') | float(100) < "
            f"states('{e['reserve_soc']}') | float(0) %}}\n"
            f"{t['reserve_below']}\n"
            "{% endif %}"
        )
    return {"type": "markdown", "content": "\n".join(lines)}


DEVICE_ROWS: Final = (
    ("window_boiler", "d_boiler"),
    ("window_washer", "d_washer"),
    ("window_dishwasher", "d_dishwasher"),
    ("window_heat_pump", "d_heat_pump"),
)


def _comparison_table(entity: str, language: str) -> str:
    """Markdown table of the cost of every strategy, cheapest first."""
    t = TEXTS[language]
    names = ", ".join(
        f"'{key}': '{name}'" for key, (name, _text) in STRATEGY_TEXTS[language].items()
    )
    return (
        f"{{% set r = state_attr('{entity}', 'results') %}}"
        f"{{% set names = {{{names}}} %}}\n"
        "{% if r %}\n"
        f"| {t['strategy']} | {t['plan_cost']} |\n"
        "|---|---|\n"
        "{% for item in r.items() | sort(attribute='1') %}"
        "| {{ names[item[0]] }} | {{ '%.2f' | format(item[1]) }} |\n"
        "{% endfor %}\n"
        f"| {t['plan_no_battery']} | "
        f"{{{{ '%.2f' | format(state_attr('{entity}', 'without_battery')) }}}} |\n"
        "{% else %}\n"
        f"{t['plan_unknown']}\n"
        "{% endif %}"
    )


def _device_table(e: Mapping[str, str], language: str) -> str:
    """Markdown table of the best start of every appliance."""
    t = TEXTS[language]
    lines = [f"| {t['d_device']} | {t['d_start']} | {t['d_saving']} |\n|---|---|---|\n"]
    for key, label in DEVICE_ROWS:
        if key not in e:
            continue
        entity = e[key]
        lines.append(
            f"| {t[label]} | "
            f"{{% set s = states('{entity}') %}}"
            "{% if s not in ['unknown', 'unavailable'] %}"
            "{{ as_timestamp(s) | timestamp_custom('%H:%M') }}"
            "{% else %}-{% endif %} | "
            f"{{% set v = state_attr('{entity}', 'saving') | float(0) %}}"
            "{{ '%.2f' | format(v) }} |\n"
        )
    return "".join(lines)


def plan_section(e: Mapping[str, str], language: str) -> dict[str, Any]:
    """The plan ahead, the strategy comparison and the appliance hours."""
    t = TEXTS[language]
    cards: list[dict[str, Any]] = [
        _heading(t["plan_title"], "mdi:calendar-clock"),
        _full({"type": "markdown", "content": t["plan_hint"]}),
    ]
    if "plan_chart" in e:
        cards.append(_full(flow_card(e["plan_chart"], "1000x600")))
    if "best_strategy" in e:
        cards.append(
            {
                "type": "markdown",
                "title": t["plan_compare"],
                "content": _comparison_table(e["best_strategy"], language),
                "grid_options": {"columns": 24},
            }
        )
    cards.append(
        {
            "type": "markdown",
            "title": t["d_title"],
            "content": _device_table(e, language),
            "grid_options": {"columns": 24},
        }
    )
    return {"type": "grid", "column_span": 4, "cards": cards}


def installation_check_section(entity: str, language: str) -> dict[str, Any]:
    """The installation check: verdict and what looks wrong, in words."""
    t = TEXTS[language]
    content = (
        f"**{t['check_state']}:** {{{{ states('{entity}') }}}}  \n"
        f"{{{{ state_attr('{entity}', 'samples') or 0 }}}} {t['check_samples']}, "
        f"{{{{ state_attr('{entity}', 'observed_minutes') or 0 }}}} "
        f"{t['check_minutes']}\n\n"
        f"{{% set f = state_attr('{entity}', 'findings') or [] %}}"
        f"{{% if f | length == 0 %}}{t['check_none']}"
        "{% else %}{% for i in f %}"
        "{% if i.severity == 'problem' %}🔴{% elif i.severity == 'warning' %}🟠"
        "{% else %}🔵{% endif %} {{ i.explanation }}\n\n"
        "{% endfor %}{% endif %}"
    )
    cards: list[dict[str, Any]] = [
        _heading(t["check_title"], "mdi:clipboard-check-outline"),
        _full({"type": "markdown", "content": t["check_hint"]}),
        _full({"type": "markdown", "content": content}),
    ]
    return {"type": "grid", "column_span": 4, "cards": cards}


# --- naming --------------------------------------------------------------------

_TRANSLITERATION = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "ø": "o"})


def slugify(text: str) -> str:
    """Slug like Home Assistant's: ASCII, lowercase, underscores."""
    text = unicodedata.normalize("NFKD", text.translate(_TRANSLITERATION))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def load_names(strings_json: Path) -> dict[str, dict[str, str]]:
    """English entity names per platform from strings.json."""
    entities = json.loads(strings_json.read_text(encoding="utf-8"))["entity"]
    return {
        platform: {key: str(meta["name"]) for key, meta in by_key.items()}
        for platform, by_key in entities.items()
    }


def _number(options: Mapping[str, Any], key: str, default: float) -> float:
    value = options.get(key)
    return default if value is None else float(value)


def has_battery(options: Mapping[str, Any]) -> bool:
    return _number(options, OPT_BATTERY_CAPACITY, DEFAULT_BATTERY_KWH) > 0


def has_ev_charger(options: Mapping[str, Any]) -> bool:
    return _number(options, OPT_EV_CHARGER, DEFAULT_EV_KW) > 0


def flow_keys(simulation: bool, options: Mapping[str, Any]) -> list[str]:
    """Power and charge sensors that exist for this installation."""
    if simulation:
        keys = [
            "pv_power",
            "load_power",
            "grid_power",
            "grid_import_power",
            "grid_export_power",
        ]
        if has_battery(options):
            keys += [
                "battery_power",
                "battery_charge_power",
                "battery_discharge_power",
                "battery_soc",
            ]
        if has_ev_charger(options):
            keys.append("ev_power")
        return keys
    keys = []
    for option, flows in OPT_ENTITY_TO_FLOW.items():
        if options.get(option):
            keys.extend(flows)
    return keys


def energy_keys(options: Mapping[str, Any]) -> list[str]:
    """Simulated energy, money and status sensors."""
    keys = [
        "pv_energy",
        "load_energy",
        "grid_import_energy",
        "grid_export_energy",
        "self_consumed_pv_energy",
    ]
    if has_battery(options):
        keys += ["battery_charge_energy", "battery_discharge_energy", "battery_losses"]
    if has_ev_charger(options):
        keys.append("ev_energy")
    return [*keys, "energy_cost", "savings", "simulation_status"]


def ids_from_registry(
    entry_id: str, entities: Iterable[tuple[str, str]]
) -> dict[str, str]:
    """Map entity keys to real entity ids using the entity registry.

    ``entities`` are (unique_id, entity_id) pairs. Unique ids are
    ``<entry_id>_<key>`` for the main device and
    ``<entry_id>_simulation_<key>`` for the simulated installation. This is
    exact whatever the Home Assistant language or the user's renames; the
    name based ``entity_ids`` below is only a fallback without a registry.
    """
    prefix = f"{entry_id}_"
    simulated = "simulation_"
    result: dict[str, str] = {}
    for unique_id, entity_id in entities:
        if not unique_id.startswith(prefix):
            continue
        key = unique_id[len(prefix) :]
        if key.startswith(simulated):
            key = key[len(simulated) :]
        result[key] = entity_id
    return result


def language_for(code: str | None) -> str:
    """Dashboard language for a Home Assistant language code."""
    return "pl" if (code or "").lower().startswith("pl") else "en"


def entity_ids(
    name: str,
    *,
    simulation: bool,
    options: Mapping[str, Any],
    names: Mapping[str, Mapping[str, str]],
) -> dict[str, str]:
    """Map sensor/select/number keys to the entity ids the integration creates.

    Fallback for use without an entity registry: assumes an English Home
    Assistant (ids from the slug of the device name plus the slug of the
    English entity name). Prefer ``ids_from_registry``.
    """
    main = slugify(name)
    simulated = slugify(f"{name} simulation")
    result: dict[str, str] = {}

    def add(platform: str, key: str, device: str) -> None:
        result[key] = f"{platform}.{device}_{slugify(names[platform][key])}"

    add("image", "flow_diagram", main)
    add("image", "flow_diagram_portrait", main)
    for key in (
        "status",
        "operating_mode",
        "source_mode",
        "recommendation",
        "safety_check",
        "control_state",
        "rce_price",
        "rce_buy_price",
        "rce_sell_price",
        "rce_status",
    ):
        add("sensor", key, main)
    add("select", "strategy", main)
    add("select", "control_mode", main)
    add("select", "rce_buy_mode", main)
    add("switch", "manual_stop", main)
    add("switch", "use_rce", main)
    add("number", "cheap_price", main)
    add("number", "expensive_price", main)
    for key in (
        "rce_buy_markup",
        "rce_sell_factor",
        "min_spread",
        "cycle_cost",
        "zone_cheap_price",
        "zone_dear_price",
        "alert_price",
    ):
        add("number", key, main)
    add("select", "tariff_mode", main)
    add("text", "zone_cheap_hours", main)
    add("switch", "ev_cheap_only", main)
    add("switch", "notifications", main)
    if simulation or any(options.get(key) for key in OPT_FORECAST_ENTITIES):
        add("sensor", "pv_forecast_remaining", main)
        add("sensor", "pv_forecast_tomorrow", main)
        for device in ("boiler", "washer", "dishwasher", "heat_pump"):
            add("sensor", f"window_{device}", main)
        if has_battery(options):
            add("image", "plan_chart", main)
            add("sensor", "plan_result", main)
            add("sensor", "best_strategy", main)
    if has_battery(options):
        add("sensor", "recommended_battery_power", main)
        add("number", "reserve_soc", main)

    flow_device = simulated if simulation else main
    for key in flow_keys(simulation, options):
        add("sensor", key, flow_device)
    if simulation:
        for key in energy_keys(options):
            add("sensor", key, simulated)
    return result


# --- YAML output ----------------------------------------------------------------

_PLAIN = re.compile(r"^[A-Za-z][A-Za-z0-9_.:/\-]*$")
_YAML_WORDS = frozenset({"true", "false", "null", "yes", "no", "on", "off", "y", "n"})
_PLAIN_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]*$")


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    text = str(value)
    if _PLAIN.match(text) and text.lower() not in _YAML_WORDS:
        return text
    return json.dumps(text, ensure_ascii=False)


def _key(key: str) -> str:
    return key if _PLAIN_KEY.match(key) else json.dumps(key, ensure_ascii=False)


def _emit(value: Any, indent: int, lines: list[str]) -> None:
    pad = "  " * indent
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, dict | list) and item:
                lines.append(f"{pad}{_key(key)}:")
                _emit(item, indent + 1, lines)
            elif isinstance(item, dict | list):
                empty = "{}" if isinstance(item, dict) else "[]"
                lines.append(f"{pad}{_key(key)}: {empty}")
            else:
                lines.append(f"{pad}{_key(key)}: {_scalar(item)}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item:
                sub: list[str] = []
                _emit(item, indent + 1, sub)
                lines.append(f"{pad}- {sub[0][len(pad) + 2 :]}")
                lines.extend(sub[1:])
            elif isinstance(item, dict | list):
                raise ValueError("empty or nested lists are not supported")
            else:
                lines.append(f"{pad}- {_scalar(item)}")
    else:
        raise TypeError(f"cannot emit {type(value).__name__} at top level")


def to_yaml(dashboard: Mapping[str, Any], header: str = "") -> str:
    """Render a JSON-like structure as block-style YAML."""
    lines = [f"# {line}".rstrip() for line in header.splitlines()]
    _emit(dict(dashboard), 0, lines)
    return "\n".join(lines) + "\n"


# --- cards --------------------------------------------------------------------------


def _heading(
    text: str,
    icon: str,
    *,
    subtitle: bool = False,
    badges: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    card: dict[str, Any] = {
        "type": "heading",
        "heading": text,
        "heading_style": "subtitle" if subtitle else "title",
        "icon": icon,
    }
    if badges:
        card["badges"] = badges
    return card


# Sections view: a section spanning N view columns has an inner grid of 12 * N
# columns and a card takes 12 of them by default (one view column). Cards that
# must use the whole section width say so explicitly.
COLUMNS_PER_SPAN: Final = 12


def _full(card: dict[str, Any]) -> dict[str, Any]:
    """Card over the whole width of its section."""
    return {**card, "grid_options": {"columns": "full"}}


def _cols(card: dict[str, Any], columns: int) -> dict[str, Any]:
    """Card over ``columns`` of the section's 12 * span columns."""
    return {**card, "grid_options": {"columns": columns}}


def _half(card: dict[str, Any]) -> dict[str, Any]:
    """Half of a two-column section (two cards per row)."""
    return _cols(card, COLUMNS_PER_SPAN)


def _tile(
    entity: str,
    *,
    name: str | None = None,
    icon: str | None = None,
    color: str | None = None,
    trend: bool = False,
    vertical: bool = False,
) -> dict[str, Any]:
    card: dict[str, Any] = {"type": "tile", "entity": entity, "vertical": vertical}
    if name:
        card["name"] = name
    if icon:
        card["icon"] = icon
    if color:
        card["color"] = color
    if trend:
        card["features"] = [{"type": "trend-graph", "hours_to_show": 24}]
        card["features_position"] = "bottom"
    return card


def flow_card(
    entity: str,
    aspect_ratio: str | None = FLOW_ASPECT_RATIO,
    media_query: str | None = None,
) -> dict[str, Any]:
    """The energy flow picture: the integration's image entity, uncropped,
    optionally shown only on screens matching ``media_query``. Without an
    aspect ratio the card takes the height of its grid rows."""
    card: dict[str, Any] = {
        "type": "picture-entity",
        "entity": entity,
        "show_name": False,
        "show_state": False,
        "fit_mode": "contain",
        "tap_action": {"action": "none"},
        "hold_action": {"action": "none"},
    }
    if aspect_ratio is not None:
        card["aspect_ratio"] = aspect_ratio
    if media_query:
        card["visibility"] = [{"condition": "screen", "media_query": media_query}]
    return card


def _shown_on(card: dict[str, Any], media_query: str) -> dict[str, Any]:
    return {
        **card,
        "visibility": [{"condition": "screen", "media_query": media_query}],
    }


def flow_block(
    e: Mapping[str, str], t: Mapping[str, str], simulation: bool
) -> list[dict[str, Any]]:
    """The diagram with its legend below, laid out for the screen class.

    Several variants share the section; the visibility conditions leave exactly
    one on screen: the tall diagram for phones, the wide diagram at full width
    on medium screens, and on large screens the wide diagram in a box of fixed
    height chosen by the window height, so that all of it fits the screen.
    """
    texts = [{"type": "markdown", "content": t["legend"]}]
    if simulation:
        texts.append({"type": "markdown", "content": t["simulated_note"]})

    if "flow_diagram_portrait" not in e:
        return [_full(flow_card(e["flow_diagram"])), *(_full(c) for c in texts)]

    def variant(
        picture: dict[str, Any], rows: int | None, query: str
    ) -> list[dict[str, Any]]:
        if rows is None:
            first = _full(picture)
        else:
            first = {**picture, "grid_options": {"columns": "full", "rows": rows}}
        return [_shown_on(card, query) for card in (first, *(_full(c) for c in texts))]

    tall = flow_card(e["flow_diagram_portrait"], FLOW_ASPECT_RATIO_PORTRAIT)
    medium = flow_card(e["flow_diagram"])
    sized = flow_card(e["flow_diagram"], aspect_ratio=None)
    cards = [
        *variant(tall, None, PHONE_QUERY),
        *variant(medium, None, MEDIUM_QUERY),
    ]
    for query, rows in large_screen_queries():
        cards += variant(sized, rows, query)
    return cards


def large_screen_queries() -> list[tuple[str, int]]:
    """Media query and grid rows of each window height class on large screens."""
    result: list[tuple[str, int]] = []
    smallest: int | None = None
    for largest, rows in HEIGHT_CLASSES:
        parts = [f"(min-width: {LARGE_MIN_WIDTH_PX}px)"]
        if smallest is not None:
            parts.append(f"(min-height: {smallest + 1}px)")
        if largest is not None:
            parts.append(f"(max-height: {largest}px)")
        result.append((" and ".join(parts), rows))
        smallest = largest
    return result


KPI_TILES: Final = (
    ("pv_power", "pv", "mdi:solar-power", "amber"),
    ("load_power", "load", "mdi:home-lightning-bolt", "green"),
    ("grid_power", "grid", "mdi:transmission-tower", "blue"),
    ("battery_power", "battery", "mdi:home-battery", "teal"),
    ("ev_power", "ev", "mdi:ev-station", "cyan"),
)

ENERGY_KEYS_SHOWN: Final = (
    "pv_energy",
    "load_energy",
    "grid_import_energy",
    "grid_export_energy",
    "self_consumed_pv_energy",
    "battery_charge_energy",
    "battery_discharge_energy",
    "battery_losses",
    "ev_energy",
    "energy_cost",
    "savings",
    "simulation_status",
)

ENERGY_ICONS: Final = {
    "pv_energy": "mdi:solar-power-variant",
    "load_energy": "mdi:home-lightning-bolt-outline",
    "grid_import_energy": "mdi:transmission-tower-import",
    "grid_export_energy": "mdi:transmission-tower-export",
    "self_consumed_pv_energy": "mdi:home-import-outline",
    "battery_charge_energy": "mdi:battery-arrow-up",
    "battery_discharge_energy": "mdi:battery-arrow-down",
    "battery_losses": "mdi:fire",
    "ev_energy": "mdi:ev-station",
    "energy_cost": "mdi:cash-minus",
    "savings": "mdi:piggy-bank-outline",
    "simulation_status": "mdi:information-outline",
}


def build_dashboard(
    entities: Mapping[str, str], *, simulation: bool, language: str = "pl"
) -> dict[str, Any]:
    """Build the dashboard for the given entity map."""
    if language not in TEXTS:
        language = "en"
    t = TEXTS[language]
    e = entities
    sections: list[dict[str, Any]] = []

    # Header: brand, status badges, one-line explanation.
    badges = [
        {"type": "entity", "entity": e[key], "show_state": True, "show_icon": True}
        for key in ("status", "operating_mode", "source_mode")
        if key in e
    ]
    hero_cards: list[dict[str, Any]] = [
        _heading(t["title"], "mdi:leaf-circle", badges=badges),
        _full({"type": "markdown", "content": f"**{t['tagline']}**  \n{t['hero']}"}),
    ]
    hero_section = {"type": "grid", "column_span": 4, "cards": hero_cards}

    # The flow diagram comes first, so it starts at the top of the screen.
    if "flow_diagram" in e:
        flow_cards: list[dict[str, Any]] = [
            _heading(t["flow"], "mdi:transmission-tower"),
            *flow_block(e, t, simulation),
        ]
        sections.append(
            {"type": "grid", "column_span": FLOW_SECTION_SPAN, "cards": flow_cards}
        )

    # Key values with 24 hour trend lines, in a narrow column beside it.
    now_cards: list[dict[str, Any]] = [
        _heading(t["now"], "mdi:flash"),
        {"type": "markdown", "content": t["now_hint"]},
    ]
    if "battery_soc" in e:
        now_cards.append(
            {
                "type": "gauge",
                "entity": e["battery_soc"],
                "name": t["battery_soc"],
                "min": 0,
                "max": 100,
                "needle": True,
                "severity": {"red": 0, "yellow": 20, "green": 50},
            }
        )
    now_cards += [
        _full(_tile(e[key], name=t[label], icon=icon, color=color, trend=True))
        for key, label, icon, color in KPI_TILES
        if key in e
    ]
    now_cards += [
        _full(
            _tile(e[key], name=t[label], icon="mdi:weather-sunny-alert", color="amber")
        )
        for key, label in (
            ("pv_forecast_remaining", "pv_forecast_today"),
            ("pv_forecast_tomorrow", "pv_forecast_tomorrow"),
        )
        if key in e
    ]
    sections.append({"type": "grid", "column_span": 1, "cards": now_cards})
    sections.append(hero_section)

    # Recommendation with its reason, in words.
    if "recommendation" in e:
        rec = e["recommendation"]
        content = (
            f"{{% set text = state_attr('{rec}', 'explanation') %}}\n"
            f"### {{{{ text if text else '{t['no_recommendation']}' }}}}"
        )
        if "strategy" in e:
            content += (
                f"\n\n{t['strategy']}: "
                f"**{{{{ state_translated('{e['strategy']}') }}}}**"
            )
        rec_cards: list[dict[str, Any]] = [
            _heading(t["recommendation"], "mdi:lightbulb-on-outline"),
            _full({"type": "markdown", "content": content}),
            _half(_tile(rec, name=t["rec_type"], icon="mdi:brain", color="green")),
        ]
        if "safety_check" in e:
            rec_cards.append(
                _half(
                    _tile(
                        e["safety_check"],
                        name=t["safety"],
                        icon="mdi:shield-check",
                        color="blue",
                    )
                )
            )
        if "recommended_battery_power" in e:
            rec_cards.append(
                _half(
                    _tile(
                        e["recommended_battery_power"],
                        name=t["rec_power"],
                        icon="mdi:battery-sync",
                        color="teal",
                    )
                )
            )
        if "strategy" in e:
            rec_cards.append(
                _half(
                    {
                        "type": "tile",
                        "entity": e["strategy"],
                        "name": t["strategy"],
                        "icon": "mdi:strategy",
                        "color": "amber",
                        "features": [{"type": "select-options"}],
                        "features_position": "bottom",
                    }
                )
            )
        # Control: what the EMS may do, what it is doing, and the stop switch.
        if "control_state" in e:
            rec_cards.append(
                _half(
                    _tile(
                        e["control_state"],
                        name=t["control_state"],
                        icon="mdi:shield-lock-outline",
                        color="blue",
                    )
                )
            )
        if "control_mode" in e:
            rec_cards.append(
                _half(
                    {
                        "type": "tile",
                        "entity": e["control_mode"],
                        "name": t["control_mode"],
                        "icon": "mdi:tune-variant",
                        "color": "green",
                        "features": [{"type": "select-options"}],
                        "features_position": "bottom",
                    }
                )
            )
        if "manual_stop" in e:
            rec_cards.append(
                _half(
                    {
                        "type": "tile",
                        "entity": e["manual_stop"],
                        "name": t["manual_stop"],
                        "icon": "mdi:hand-back-right",
                        "color": "red",
                        "features": [{"type": "toggle"}],
                        "features_position": "bottom",
                    }
                )
            )
        rec_cards.append(
            _full(
                {"type": "markdown", "title": t["howto_title"], "content": t["howto"]}
            )
        )
        settings = [
            {"entity": e[key], "name": t[label]}
            for key, label in (
                ("reserve_soc", "s_reserve"),
                ("cheap_price", "s_cheap"),
                ("expensive_price", "s_expensive"),
            )
            if key in e
        ]
        if settings:
            rec_cards.append(
                _full(
                    {"type": "entities", "title": t["settings"], "entities": settings}
                )
            )
            if "reserve_soc" in e and "strategy" in e:
                rec_cards.append(_full(reserve_status(e, t, simulation)))
            if "tariff_mode" in e:
                rec_cards.append(
                    _full({"type": "markdown", "content": t["settings_zone_note"]})
                )
        sections.append({"type": "grid", "column_span": 2, "cards": rec_cards})

    # Market prices (RCE): current prices, the switch, the best and worst hours.
    if "rce_price" in e:
        price = e["rce_price"]
        best_hours = (
            f"{{% set c = state_attr('{price}', 'cheapest_hours') %}}"
            f"{{% set w = state_attr('{price}', 'priciest_hours') %}}"
            f"**{t['rce_best']}:** {{{{ c | join(', ') if c else '-' }}}}  \n"
            f"**{t['rce_worst']}:** {{{{ w | join(', ') if w else '-' }}}}  \n"
            f"{t['rce_best_note']}"
        )
        rce_cards: list[dict[str, Any]] = [
            _heading(t["rce_title"], "mdi:chart-bell-curve-cumulative"),
            _full({"type": "markdown", "content": t["rce_hint"]}),
            _half(
                _tile(price, name=t["rce_now"], icon="mdi:cash-clock", color="amber")
            ),
        ]
        for key, label, icon, color in (
            ("rce_sell_price", "rce_sell", "mdi:cash-plus", "green"),
            ("rce_buy_price", "rce_buy", "mdi:cash-minus", "red"),
            ("rce_status", "rce_status", "mdi:cloud-download-outline", "blue"),
        ):
            if key in e:
                rce_cards.append(
                    _half(_tile(e[key], name=t[label], icon=icon, color=color))
                )
        if "use_rce" in e:
            rce_cards.append(
                _half(
                    {
                        "type": "tile",
                        "entity": e["use_rce"],
                        "name": t["use_rce"],
                        "icon": "mdi:cloud-sync-outline",
                        "color": "amber",
                        "features": [{"type": "toggle"}],
                        "features_position": "bottom",
                    }
                )
            )
        if "rce_buy_mode" in e:
            rce_cards.append(
                _half(
                    {
                        "type": "tile",
                        "entity": e["rce_buy_mode"],
                        "name": t["rce_buy_mode"],
                        "icon": "mdi:cash-register",
                        "color": "green",
                        "features": [{"type": "select-options"}],
                        "features_position": "bottom",
                    }
                )
            )
        rce_cards.append(_full({"type": "markdown", "content": best_hours}))
        rce_settings = [
            {"entity": e[key], "name": t[label]}
            for key, label in (
                ("rce_buy_markup", "s_markup"),
                ("rce_sell_factor", "s_sell_factor"),
                ("min_spread", "s_spread"),
            )
            if key in e
        ]
        if rce_settings:
            rce_cards.append(
                _full(
                    {
                        "type": "entities",
                        "title": t["rce_settings"],
                        "entities": rce_settings,
                    }
                )
            )
        # Tariff zones, battery wear and the settings of the car and the alerts.
        for title, rows in (
            (
                "tariff_title",
                (
                    ("tariff_mode", "t_tariff"),
                    ("zone_cheap_price", "t_zone_cheap"),
                    ("zone_dear_price", "t_zone_dear"),
                    ("zone_cheap_hours", "t_zone_hours"),
                    ("cycle_cost", "t_cycle"),
                ),
            ),
            (
                "alerts_title",
                (
                    ("ev_cheap_only", "t_ev_cheap"),
                    ("notifications", "t_notify"),
                    ("alert_price", "t_alert_price"),
                ),
            ),
        ):
            entries = [
                {"entity": e[key], "name": t[label]} for key, label in rows if key in e
            ]
            if entries:
                rce_cards.append(
                    _full({"type": "entities", "title": t[title], "entities": entries})
                )
        sections.append({"type": "grid", "column_span": 2, "cards": rce_cards})

    if "installation_check" in e:
        sections.append(installation_check_section(e["installation_check"], language))

    if "window_boiler" in e:
        sections.append(plan_section(e, language))

    if "strategy" in e:
        sections.append(strategy_section(e["strategy"], language))

    # History: full width, two graphs side by side, legend with readable names.
    history_span = 4
    history: list[dict[str, Any]] = [_heading(t["history"], "mdi:chart-line")]
    labels = {key: t[label] for key, label, _icon, _color in KPI_TILES}
    power = [
        {"entity": e[k], "name": labels[k]}
        for k in ("pv_power", "load_power", "grid_power", "battery_power", "ev_power")
        if k in e
    ]
    graphs: list[dict[str, Any]] = []
    if power:
        graphs.append(
            {
                "type": "history-graph",
                "title": t["power_history"],
                "hours_to_show": 24,
                "entities": power,
            }
        )
    if "battery_soc" in e:
        graphs.append(
            {
                "type": "history-graph",
                "title": t["battery_soc"],
                "hours_to_show": 24,
                "entities": [{"entity": e["battery_soc"], "name": t["battery_soc"]}],
            }
        )
    if "rce_price" in e:
        graphs.append(
            {
                "type": "history-graph",
                "title": t["rce_history"],
                "hours_to_show": 24,
                "entities": [{"entity": e["rce_price"], "name": t["rce_now"]}],
            }
        )
    width = COLUMNS_PER_SPAN * history_span // max(len(graphs), 1)
    history += [_cols(graph, width) for graph in graphs]
    sections.append({"type": "grid", "column_span": history_span, "cards": history})

    # Energy totals and money (simulation only).
    energy = [e[key] for key in ENERGY_KEYS_SHOWN if key in e]
    if energy:
        cards: list[dict[str, Any]] = [
            _heading(t["energy"], "mdi:cash"),
            _full(
                {
                    "type": "markdown",
                    "content": t["energy_hint" if simulation else "energy_hint_real"],
                }
            ),
        ]
        # Four per row, each with a short explicit name (the entity's own name
        # would start with the long device name and be cut off).
        cards += [
            _cols(
                _tile(e[key], name=t[f"e_{key}"], icon=ENERGY_ICONS.get(key)),
                COLUMNS_PER_SPAN,
            )
            for key in ENERGY_KEYS_SHOWN
            if key in e
        ]
        sections.append({"type": "grid", "column_span": 4, "cards": cards})

    return {
        "title": t["title_simulation"] if simulation else t["title"],
        "views": [
            {
                "title": t["view"],
                "path": "flow",
                "icon": "mdi:transmission-tower",
                "type": "sections",
                "max_columns": 4,
                "theme": THEME_NAME,
                "sections": sections,
            }
        ],
    }


def collect_entities(node: Any) -> set[str]:
    """All entity ids referenced anywhere in a dashboard structure."""
    found: set[str] = set()
    if isinstance(node, dict):
        entity = node.get("entity")
        if isinstance(entity, str):
            found.add(entity)
        entity_list = node.get("entities")
        if isinstance(entity_list, list):
            found.update(x for x in entity_list if isinstance(x, str))
        for value in node.values():
            found |= collect_entities(value)
    elif isinstance(node, list):
        for item in node:
            found |= collect_entities(item)
    return found


GENERATED_HEADER: Final = (
    "SzychTech EMS - example dashboard (native Home Assistant cards only).\n"
    "Generated by scripts/make_dashboard.py or the szychtech_ems.export_dashboard\n"
    "service; entity ids follow your installation. Re-generate instead of editing.\n"
    "Install themes/szychtech_ems.yaml for the full look (see README)."
)


def render_entities(
    entities: Mapping[str, str], *, simulation: bool, language: str = "pl"
) -> str:
    """Dashboard YAML for an entity map (from the registry or from names)."""
    dashboard = build_dashboard(entities, simulation=simulation, language=language)
    return to_yaml(dashboard, GENERATED_HEADER)


def render(
    name: str,
    *,
    simulation: bool,
    options: Mapping[str, Any],
    names: Mapping[str, Mapping[str, str]],
    language: str = "pl",
) -> str:
    """Dashboard YAML for one installation, entity ids derived from names."""
    entities = entity_ids(name, simulation=simulation, options=options, names=names)
    return render_entities(entities, simulation=simulation, language=language)

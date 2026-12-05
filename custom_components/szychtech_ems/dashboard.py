"""Example Lovelace dashboard (energy flow tab) built from native HA cards.

Standard library only and no relative imports, so the same module is used by
the Home Assistant integration (``export_dashboard`` service), the developer
script ``scripts/make_dashboard.py`` and the unit tests.

The dashboard contains only built-in cards (picture-elements, tile with a
trend graph, gauge, history-graph, markdown, entities, heading). The diagram
is a static SVG plus small animated SVG overlays served by the integration
(``/szychtech_ems/flow_*.svg``); an overlay is shown only while its flow is
active. The look follows szychtech.pl through the ``SzychTech`` theme
(``themes/szychtech_ems.yaml``), which the view selects for itself.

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

FRONTEND_URL: Final = "/szychtech_ems"
THEME_NAME: Final = "SzychTech"
ARROW_THRESHOLD_W: Final = 50
IDLE_MARGIN_W: Final = 0.05
LANGUAGES: Final = ("pl", "en")
DASHBOARD_FILENAME: Final = "szychtech_energy_flow.yaml"

# Option names, kept in sync with const.py by tests/unit/test_dashboard.py.
OPT_BATTERY_CAPACITY: Final = "battery_capacity_kwh"
OPT_EV_CHARGER: Final = "ev_charger_kw"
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
            "Animowane strzałki pokazują, dokąd płynie energia. Pojawiają się "
            "tylko przy mocy powyżej 50 W, a kolor wskazuje źródło."
        ),
        "now": "Najważniejsze wartości",
        "now_hint": "Moc chwilowa i wykres z ostatnich 24 godzin.",
        "pv": "Produkcja PV",
        "load": "Zużycie domu",
        "grid": "Sieć (+ pobór, - oddawanie)",
        "battery": "Magazyn (+ ładowanie, - rozładowanie)",
        "ev": "Ładowarka EV",
        "battery_soc": "Naładowanie magazynu",
        "l_pv": "Produkcja",
        "l_grid_in": "Pobór",
        "l_grid_out": "Oddawanie",
        "l_grid_idle": "Bez przepływu",
        "l_bat_in": "Ładowanie",
        "l_bat_out": "Rozładowanie",
        "l_bat_idle": "Spoczynek",
        "l_soc": "Naładowanie",
        "l_ev_on": "Ładowanie",
        "l_ev_off": "Nie ładuje",
        "recommendation": "Rekomendacja EMS",
        "no_recommendation": "Brak rekomendacji.",
        "strategy": "Strategia",
        "rec_type": "Rodzaj rekomendacji",
        "safety": "Kontrola bezpieczeństwa",
        "rec_power": "Zalecana moc magazynu",
        "howto_title": "Jak to czytać",
        "howto": (
            "**Rekomendacja** to propozycja optymalizatora wraz z uzasadnieniem. "
            "**Kontrola bezpieczeństwa** to niezależny walidator, który może "
            "zmniejszyć albo odrzucić każdą komendę. Dodatnia moc magazynu "
            "oznacza ładowanie, ujemna rozładowanie. **EMS tylko monitoruje i "
            "rekomenduje:** nic nie jest wysyłane do urządzeń."
        ),
        "settings": "Ustawienia optymalizacji",
        "s_reserve": "Rezerwa baterii: nie schodź poniżej",
        "s_cheap": "Energia tania: ładuj z sieci poniżej ceny",
        "s_expensive": "Energia droga: rozładowuj powyżej ceny",
        "history": "Historia z 24 godzin",
        "power_history": "Moce",
        "energy": "Energia i oszczędności",
        "energy_hint": "Sumy od uruchomienia symulacji.",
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
            "Animated arrows show where energy flows. They appear only above "
            "50 W, and the colour tells the source."
        ),
        "now": "Key values",
        "now_hint": "Current power and a graph of the last 24 hours.",
        "pv": "PV production",
        "load": "House consumption",
        "grid": "Grid (+ import, - export)",
        "battery": "Storage (+ charging, - discharging)",
        "ev": "EV charger",
        "battery_soc": "Storage charge",
        "l_pv": "Production",
        "l_grid_in": "Import",
        "l_grid_out": "Export",
        "l_grid_idle": "No flow",
        "l_bat_in": "Charging",
        "l_bat_out": "Discharging",
        "l_bat_idle": "Idle",
        "l_soc": "Charge",
        "l_ev_on": "Charging",
        "l_ev_off": "Not charging",
        "recommendation": "EMS recommendation",
        "no_recommendation": "No recommendation.",
        "strategy": "Strategy",
        "rec_type": "Recommendation type",
        "safety": "Safety check",
        "rec_power": "Recommended storage power",
        "howto_title": "How to read this",
        "howto": (
            "The **recommendation** is the optimiser's proposal with its "
            "reason. The **safety check** is an independent validator that may "
            "reduce or reject any command. Positive storage power means "
            "charging, negative discharging. **The EMS only monitors and "
            "recommends:** nothing is sent to devices."
        ),
        "settings": "Optimisation settings",
        "s_reserve": "Battery reserve: do not go below",
        "s_cheap": "Cheap energy: charge from the grid below the price",
        "s_expensive": "Expensive energy: discharge above the price",
        "history": "24 hour history",
        "power_history": "Power",
        "energy": "Energy and savings",
        "energy_hint": "Totals since the simulation started.",
        "simulated_note": "All values are simulated: the system runs without hardware.",
    },
}

# Placement (in the 800 x 560 SVG) of the live labels.
_W, _H = 800.0, 560.0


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

    for key in (
        "status",
        "operating_mode",
        "source_mode",
        "recommendation",
        "safety_check",
    ):
        add("sensor", key, main)
    add("select", "strategy", main)
    add("number", "cheap_price", main)
    add("number", "expensive_price", main)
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


# --- flow diagram ----------------------------------------------------------------


def _percent(value: float, total: float) -> str:
    return f"{value / total * 100:.2f}%"


def _cond(
    entity: str, *, above: float | None = None, below: float | None = None
) -> dict[str, Any]:
    condition: dict[str, Any] = {"condition": "numeric_state", "entity": entity}
    if above is not None:
        condition["above"] = above
    if below is not None:
        condition["below"] = below
    return condition


def _when(
    conditions: list[dict[str, Any]], elements: list[dict[str, Any]]
) -> dict[str, Any]:
    """Elements shown only while all conditions hold."""
    return {"type": "conditional", "conditions": conditions, "elements": elements}


def _overlay(name: str) -> dict[str, Any]:
    """Full-size animated SVG laid over the diagram."""
    return {
        "type": "image",
        "image": f"{FRONTEND_URL}/{name}.svg",
        "style": {
            "left": "0%",
            "top": "0%",
            "width": "100%",
            "height": "100%",
            "transform": "none",
            "pointer-events": "none",
        },
    }


def _label(
    entity: str, x: float, y: float, *, align: str = "center", prefix: str = ""
) -> dict[str, Any]:
    """Live value with an explanatory prefix, e.g. "Discharging · 500 W"."""
    transform = "translate(-50%, -50%)" if align == "center" else "translate(0, -50%)"
    element: dict[str, Any] = {
        "type": "state-label",
        "entity": entity,
        "style": {
            "left": _percent(x, _W),
            "top": _percent(y, _H),
            "transform": transform,
            "font-size": "clamp(10px, 2vw, 18px)",
            "font-weight": "600",
            "color": "var(--primary-text-color)",
            "text-shadow": "0 0 10px rgba(4, 20, 13, 0.95)",
            "white-space": "nowrap",
            "pointer-events": "none",
        },
    }
    if prefix:
        element["prefix"] = f"{prefix} · "
    return element


def flow_card(entities: Mapping[str, str], language: str) -> dict[str, Any]:
    """The picture-elements card: diagram, animated flows and live labels."""
    e = entities
    t = TEXTS.get(language, TEXTS["en"])
    on, off = ARROW_THRESHOLD_W, -ARROW_THRESHOLD_W
    # Home Assistant's above/below are strict. The idle band reaches slightly
    # past the thresholds so that exactly +-50 W still shows a label; sensor
    # values are rounded to 0.1 W, so exactly one label is always visible.
    idle_on, idle_off = on + IDLE_MARGIN_W, off - IDLE_MARGIN_W
    elements: list[dict[str, Any]] = []

    # Animated flows, shown only while the flow is active.
    if "pv_power" in e:
        elements.append(_when([_cond(e["pv_power"], above=on)], [_overlay("flow_pv")]))
    if "grid_power" in e:
        grid = e["grid_power"]
        elements += [
            _when([_cond(grid, above=on)], [_overlay("flow_grid_in")]),
            _when([_cond(grid, below=off)], [_overlay("flow_grid_out")]),
        ]
    if "ev_power" in e:
        elements.append(_when([_cond(e["ev_power"], above=on)], [_overlay("flow_ev")]))
    if "battery_power" in e:
        battery = e["battery_power"]
        elements += [
            _when([_cond(battery, above=on)], [_overlay("flow_battery_in")]),
            _when([_cond(battery, below=off)], [_overlay("flow_battery_out")]),
        ]

    # Labels: what is happening, in words, plus the value.
    if "pv_power" in e:
        elements.append(_label(e["pv_power"], 470, 102, align="left", prefix=t["l_pv"]))
    if "load_power" in e:
        elements.append(_label(e["load_power"], 400, 344))

    if "grid_power" in e:
        grid = e["grid_power"]
        if "grid_import_power" in e and "grid_export_power" in e:
            elements += [
                _when(
                    [_cond(grid, above=on)],
                    [_label(e["grid_import_power"], 112, 400, prefix=t["l_grid_in"])],
                ),
                _when(
                    [_cond(grid, below=off)],
                    [_label(e["grid_export_power"], 112, 400, prefix=t["l_grid_out"])],
                ),
                _when(
                    [_cond(grid, above=idle_off, below=idle_on)],
                    [_label(grid, 112, 400, prefix=t["l_grid_idle"])],
                ),
            ]
        else:
            elements.append(_label(grid, 112, 400))

    if "ev_power" in e:
        ev = e["ev_power"]
        elements += [
            _when([_cond(ev, above=on)], [_label(ev, 688, 400, prefix=t["l_ev_on"])]),
            _when(
                [_cond(ev, below=idle_on)],
                [_label(ev, 688, 400, prefix=t["l_ev_off"])],
            ),
        ]

    if "battery_power" in e:
        battery = e["battery_power"]
        if "battery_charge_power" in e and "battery_discharge_power" in e:
            elements += [
                _when(
                    [_cond(battery, above=on)],
                    [
                        _label(
                            e["battery_charge_power"],
                            470,
                            500,
                            align="left",
                            prefix=t["l_bat_in"],
                        )
                    ],
                ),
                _when(
                    [_cond(battery, below=off)],
                    [
                        _label(
                            e["battery_discharge_power"],
                            470,
                            500,
                            align="left",
                            prefix=t["l_bat_out"],
                        )
                    ],
                ),
                _when(
                    [_cond(battery, above=idle_off, below=idle_on)],
                    [_label(battery, 470, 500, align="left", prefix=t["l_bat_idle"])],
                ),
            ]
        else:
            elements.append(_label(battery, 470, 500, align="left"))
    if "battery_soc" in e:
        elements.append(
            _label(e["battery_soc"], 470, 526, align="left", prefix=t["l_soc"])
        )

    return {
        "type": "picture-elements",
        "image": f"{FRONTEND_URL}/flow_{language}.svg",
        "elements": elements,
    }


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


def _half(card: dict[str, Any]) -> dict[str, Any]:
    """Place a card on half of its section's width (two per row)."""
    return {**card, "grid_options": {"columns": 6}}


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
        {"type": "markdown", "content": f"**{t['tagline']}**  \n{t['hero']}"},
    ]
    sections.append({"type": "grid", "column_span": 4, "cards": hero_cards})

    # Flow diagram and legend.
    flow_cards: list[dict[str, Any]] = [
        _heading(t["flow"], "mdi:transmission-tower"),
        flow_card(e, language),
        {"type": "markdown", "content": t["legend"]},
    ]
    if simulation:
        flow_cards.append({"type": "markdown", "content": t["simulated_note"]})
    sections.append({"type": "grid", "column_span": 2, "cards": flow_cards})

    # Key values with 24 hour trend lines.
    now_cards: list[dict[str, Any]] = [
        _heading(t["now"], "mdi:flash"),
        {"type": "markdown", "content": t["now_hint"]},
    ]
    if "battery_soc" in e:
        now_cards.append(
            _half(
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
        )
    now_cards += [
        _half(_tile(e[key], name=t[label], icon=icon, color=color, trend=True))
        for key, label, icon, color in KPI_TILES
        if key in e
    ]
    sections.append({"type": "grid", "column_span": 2, "cards": now_cards})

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
            {"type": "markdown", "content": content},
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
        rec_cards.append(
            {"type": "markdown", "title": t["howto_title"], "content": t["howto"]}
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
                {"type": "entities", "title": t["settings"], "entities": settings}
            )
        sections.append({"type": "grid", "column_span": 2, "cards": rec_cards})

    # History.
    history: list[dict[str, Any]] = [_heading(t["history"], "mdi:chart-line")]
    power = [
        e[k]
        for k in ("pv_power", "load_power", "grid_power", "battery_power")
        if k in e
    ]
    if power:
        history.append(
            {
                "type": "history-graph",
                "title": t["power_history"],
                "hours_to_show": 24,
                "entities": power,
            }
        )
    if "battery_soc" in e:
        history.append(
            {
                "type": "history-graph",
                "title": t["battery_soc"],
                "hours_to_show": 24,
                "entities": [e["battery_soc"]],
            }
        )
    sections.append({"type": "grid", "column_span": 2, "cards": history})

    # Energy totals and money (simulation only).
    energy = [e[key] for key in ENERGY_KEYS_SHOWN if key in e]
    if energy:
        cards: list[dict[str, Any]] = [
            _heading(t["energy"], "mdi:cash"),
            {"type": "markdown", "content": t["energy_hint"]},
        ]
        cards += [
            {**_tile(entity, vertical=True), "grid_options": {"columns": 4}}
            for entity in energy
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

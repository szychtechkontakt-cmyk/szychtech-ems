"""Example Lovelace dashboard (energy flow tab) built from native HA cards.

Standard library only and no relative imports, so the same module is used by
the Home Assistant integration tests, the developer script
``scripts/make_dashboard.py`` and the unit tests.

The dashboard contains only built-in cards (picture-elements, tile, gauge,
history-graph, markdown, entities). The picture behind the flow diagram is a
static SVG served by the integration (``/szychtech_ems/flow_<lang>.svg``).

Entity ids depend on the installation name, the data source (simulation or
real sensors) and the installed devices; ``entity_ids`` works them out so the
dashboard references exactly the entities the integration creates.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Final

FRONTEND_URL: Final = "/szychtech_ems"
ARROW_THRESHOLD_W: Final = 50
LANGUAGES: Final = ("pl", "en")
DASHBOARD_FILENAME: Final = "szychtech_energy_flow.yaml"

# Option names, kept in sync with const.py by tests/unit/test_dashboard.py.
OPT_BATTERY_CAPACITY: Final = "battery_capacity_kwh"
OPT_EV_CHARGER: Final = "ev_charger_kw"
OPT_ENTITY_TO_FLOW: Final[dict[str, tuple[str, ...]]] = {
    "pv_power_entity": ("pv_power",),
    "load_power_entity": ("load_power",),
    "grid_power_entity": ("grid_power", "grid_import_power", "grid_export_power"),
    "battery_power_entity": ("battery_power",),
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
        "flow": "Przepływ energii",
        "now": "Teraz",
        "battery_soc": "Naładowanie baterii",
        "recommendation": "Rekomendacja EMS",
        "no_recommendation": "Brak rekomendacji.",
        "monitoring_note": (
            "EMS pracuje w trybie monitorowania: rekomendacje nie są "
            "wykonywane i niczego nie sterują."
        ),
        "simulated_note": "Wszystkie wartości są symulowane.",
        "settings": "Ustawienia optymalizacji",
        "history": "Historia (24 h)",
        "power_history": "Moce",
        "energy": "Energia i oszczędności",
    },
    "en": {
        "title": "SzychTech EMS",
        "title_simulation": "SzychTech EMS (simulation)",
        "view": "Energy flow",
        "flow": "Energy flow",
        "now": "Now",
        "battery_soc": "Battery charge",
        "recommendation": "EMS recommendation",
        "no_recommendation": "No recommendation.",
        "monitoring_note": (
            "The EMS is in monitoring mode: recommendations are not executed "
            "and control nothing."
        ),
        "simulated_note": "All values are simulated.",
        "settings": "Optimisation settings",
        "history": "History (24 h)",
        "power_history": "Power",
        "energy": "Energy and savings",
    },
}

# Placement (in the 800 x 560 SVG) of live values and flow arrows.
_W, _H = 800.0, 560.0
COLORS: Final = {
    "pv": "#f5a623",
    "grid": "#3b82f6",
    "battery": "#a855f7",
    "ev": "#14b8a6",
}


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
            keys += ["battery_power", "battery_soc"]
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

    for key in ("status", "recommendation", "safety_check"):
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
                lines.append(
                    f"{pad}{_key(key)}: {'{}' if isinstance(item, dict) else '[]'}"
                )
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


# --- cards ------------------------------------------------------------------------


def _percent(value: float, total: float) -> str:
    return f"{value / total * 100:.2f}%"


def _label(entity: str, x: float, y: float, *, align: str = "center") -> dict[str, Any]:
    transform = "translate(-50%, -50%)" if align == "center" else "translate(0, -50%)"
    return {
        "type": "state-label",
        "entity": entity,
        "style": {
            "left": _percent(x, _W),
            "top": _percent(y, _H),
            "transform": transform,
            "font-size": "clamp(11px, 2.3vw, 20px)",
            "font-weight": "600",
            "color": "var(--primary-text-color)",
            "white-space": "nowrap",
            "pointer-events": "none",
        },
    }


def _arrow(
    entity: str, icon: str, x: float, y: float, color: str, *, above: bool
) -> dict[str, Any]:
    """Arrow shown while ``entity`` is above (or below) the threshold."""
    condition: dict[str, Any] = {"condition": "numeric_state", "entity": entity}
    if above:
        condition["above"] = ARROW_THRESHOLD_W
    else:
        condition["below"] = -ARROW_THRESHOLD_W
    return {
        "type": "conditional",
        "conditions": [condition],
        "elements": [
            {
                "type": "icon",
                "icon": icon,
                "style": {
                    "left": _percent(x, _W),
                    "top": _percent(y, _H),
                    "transform": "translate(-50%, -50%)",
                    "color": color,
                    "--mdc-icon-size": "clamp(18px, 4vw, 34px)",
                    "pointer-events": "none",
                },
            }
        ],
    }


def flow_card(entities: Mapping[str, str], language: str) -> dict[str, Any]:
    """The picture-elements card: diagram, live values and flow arrows."""
    e = entities
    elements: list[dict[str, Any]] = []
    if "pv_power" in e:
        elements += [
            _label(e["pv_power"], 470, 108, align="left"),
            _arrow(
                e["pv_power"],
                "mdi:chevron-double-down",
                400,
                177,
                COLORS["pv"],
                above=True,
            ),
        ]
    if "load_power" in e:
        elements.append(_label(e["load_power"], 400, 346))
    if "grid_power" in e:
        elements += [
            _label(e["grid_power"], 105, 404),
            _arrow(
                e["grid_power"],
                "mdi:chevron-double-right",
                241,
                290,
                COLORS["grid"],
                above=True,
            ),
            _arrow(
                e["grid_power"],
                "mdi:chevron-double-left",
                241,
                290,
                COLORS["grid"],
                above=False,
            ),
        ]
    if "ev_power" in e:
        elements += [
            _label(e["ev_power"], 695, 404),
            _arrow(
                e["ev_power"],
                "mdi:chevron-double-right",
                559,
                290,
                COLORS["ev"],
                above=True,
            ),
        ]
    if "battery_power" in e:
        elements += [
            _label(e["battery_power"], 470, 502, align="left"),
            _arrow(
                e["battery_power"],
                "mdi:chevron-double-down",
                400,
                404,
                COLORS["battery"],
                above=True,
            ),
            _arrow(
                e["battery_power"],
                "mdi:chevron-double-up",
                400,
                404,
                COLORS["battery"],
                above=False,
            ),
        ]
    if "battery_soc" in e:
        elements.append(_label(e["battery_soc"], 470, 528, align="left"))
    return {
        "type": "picture-elements",
        "image": f"{FRONTEND_URL}/flow_{language}.svg",
        "elements": elements,
    }


def _tile(entity: str, **extra: Any) -> dict[str, Any]:
    return {"type": "tile", "entity": entity, "vertical": False, **extra}


def _heading(text: str, icon: str) -> dict[str, Any]:
    return {"type": "heading", "heading": text, "icon": icon}


def build_dashboard(
    entities: Mapping[str, str], *, simulation: bool, language: str = "pl"
) -> dict[str, Any]:
    """Build the dashboard for the given entity map (see ``entity_ids``)."""
    if language not in TEXTS:
        language = "en"
    t = TEXTS[language]
    e = entities

    def present(*keys: str) -> list[str]:
        return [e[k] for k in keys if k in e]

    sections: list[dict[str, Any]] = []

    flow_cards: list[dict[str, Any]] = [
        _heading(t["flow"], "mdi:transmission-tower"),
        flow_card(e, language),
    ]
    if simulation:
        flow_cards.append({"type": "markdown", "content": t["simulated_note"]})
    sections.append({"type": "grid", "column_span": 2, "cards": flow_cards})

    now_cards: list[dict[str, Any]] = [_heading(t["now"], "mdi:flash")]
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
        _tile(entity)
        for entity in present(
            "pv_power", "load_power", "grid_power", "battery_power", "ev_power"
        )
    ]
    sections.append({"type": "grid", "cards": now_cards})

    if "recommendation" in e:
        rec = e["recommendation"]
        template = (
            f"{{% set text = state_attr('{rec}', 'explanation') %}}"
            f"{{{{ text if text else '{t['no_recommendation']}' }}}}"
            f"\n\n*{t['monitoring_note']}*"
        )
        cards: list[dict[str, Any]] = [
            _heading(t["recommendation"], "mdi:lightbulb-on-outline"),
            {"type": "markdown", "content": template},
            *(
                _tile(x)
                for x in present(
                    "recommendation", "safety_check", "recommended_battery_power"
                )
            ),
        ]
        if "strategy" in e:
            cards.append(
                {
                    "type": "tile",
                    "entity": e["strategy"],
                    "features": [{"type": "select-options"}],
                }
            )
        settings = present("reserve_soc", "cheap_price", "expensive_price")
        if settings:
            cards.append(
                {"type": "entities", "title": t["settings"], "entities": settings}
            )
        sections.append({"type": "grid", "cards": cards})

    history: list[dict[str, Any]] = [_heading(t["history"], "mdi:chart-line")]
    power = present("pv_power", "load_power", "grid_power", "battery_power")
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

    energy = present(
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
    if energy:
        sections.append(
            {
                "type": "grid",
                "column_span": 2,
                "cards": [
                    _heading(t["energy"], "mdi:cash"),
                    *(_tile(x) for x in energy),
                ],
            }
        )

    return {
        "title": t["title_simulation"] if simulation else t["title"],
        "views": [
            {
                "title": t["view"],
                "path": "flow",
                "icon": "mdi:transmission-tower",
                "type": "sections",
                "max_columns": 3,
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
    "Generated by scripts/make_dashboard.py; entity ids follow the installation\n"
    "name. Re-generate instead of editing: python scripts/make_dashboard.py --help"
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

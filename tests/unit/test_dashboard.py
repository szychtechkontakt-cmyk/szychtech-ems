"""Tests for the example dashboard (dashboard.py, scripts/make_dashboard.py)."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import dashboard
import pytest
import yaml

import const

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = REPO_ROOT / "custom_components" / "szychtech_ems"
NAMES = dashboard.load_names(INTEGRATION / "strings.json")

SIM_DEFAULT: dict[str, Any] = {}
ENTITIES: dict[str, Any] = {
    "pv_power_entity": "sensor.inverter_pv",
    "load_power_entity": "sensor.house",
    "grid_power_entity": "sensor.meter",
    "battery_power_entity": "sensor.bat_p",
    "battery_soc_entity": "sensor.bat_soc",
    "ev_power_entity": "sensor.wallbox",
}


def ids(
    name: str = "Dom", *, simulation: bool = True, **options: Any
) -> dict[str, str]:
    return dashboard.entity_ids(
        name, simulation=simulation, options=options, names=NAMES
    )


# --- naming ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("Dom", "dom"),
        ("Garaż", "garaz"),
        ("Dom nad jeziorem", "dom_nad_jeziorem"),
        ("  Mój Dom!  ", "moj_dom"),
        ("Dom simulation", "dom_simulation"),
        ("PV power", "pv_power"),
        ("Żółć", "zolc"),
    ],
)
def test_slugify(text: str, slug: str) -> None:
    assert dashboard.slugify(text) == slug


def test_known_entity_ids_match_the_integration() -> None:
    """These ids are asserted against real Home Assistant in CI as well."""
    e = ids()
    assert e["pv_power"] == "sensor.dom_simulation_pv_power"
    assert e["load_power"] == "sensor.dom_simulation_house_consumption"
    assert e["battery_soc"] == "sensor.dom_simulation_battery_charge"
    assert e["ev_power"] == "sensor.dom_simulation_ev_charging_power"
    assert e["status"] == "sensor.dom_status"
    assert e["recommendation"] == "sensor.dom_recommendation"
    assert e["strategy"] == "select.dom_strategy"
    assert e["reserve_soc"] == "number.dom_battery_reserve"
    assert e["cheap_price"] == "number.dom_cheap_energy_price"


def test_polish_installation_name_is_transliterated() -> None:
    assert ids("Garaż")["status"] == "sensor.garaz_status"
    assert ids("Garaż")["pv_power"] == "sensor.garaz_simulation_pv_power"


def test_every_key_has_an_english_name_for_its_platform() -> None:
    """entity_ids raises KeyError when strings.json lacks a name."""
    for simulation, options in (
        (True, SIM_DEFAULT),
        (True, {"battery_capacity_kwh": 0, "ev_charger_kw": 0}),
        (False, ENTITIES),
    ):
        assert ids(simulation=simulation, **options)


# --- which entities exist ------------------------------------------------------------


def test_simulation_without_battery_and_ev_drops_their_entities() -> None:
    e = ids(battery_capacity_kwh=0, ev_charger_kw=0)
    for gone in (
        "battery_power",
        "battery_soc",
        "ev_power",
        "battery_charge_energy",
        "battery_losses",
        "ev_energy",
        "recommended_battery_power",
        "reserve_soc",
    ):
        assert gone not in e
    assert "pv_power" in e
    assert "savings" in e


def test_entities_mode_follows_the_configured_sensors() -> None:
    e = ids(simulation=False, **ENTITIES)
    assert e["pv_power"] == "sensor.dom_pv_power"
    assert e["grid_import_power"] == "sensor.dom_grid_import"
    assert "savings" not in e  # simulation-only
    assert "pv_energy" not in e

    minimal = ids(
        simulation=False,
        pv_power_entity="sensor.a",
        load_power_entity="sensor.b",
        battery_capacity_kwh=0,
    )
    assert {"pv_power", "load_power"} <= minimal.keys()
    assert (
        not {"grid_power", "battery_power", "ev_power", "battery_soc"} & minimal.keys()
    )


# --- dashboard structure -------------------------------------------------------------


def build(
    *, simulation: bool = True, language: str = "pl", **options: Any
) -> dict[str, Any]:
    return dashboard.build_dashboard(
        ids(simulation=simulation, **options), simulation=simulation, language=language
    )


@pytest.mark.parametrize("language", dashboard.LANGUAGES)
@pytest.mark.parametrize(
    ("simulation", "options"),
    [
        (True, SIM_DEFAULT),
        (True, {"battery_capacity_kwh": 0, "ev_charger_kw": 0}),
        (False, ENTITIES),
        (False, {"pv_power_entity": "sensor.a", "load_power_entity": "sensor.b"}),
    ],
)
def test_only_existing_entities_are_referenced(
    language: str, simulation: bool, options: dict[str, Any]
) -> None:
    entities = ids(simulation=simulation, **options)
    result = dashboard.build_dashboard(
        entities, simulation=simulation, language=language
    )
    referenced = dashboard.collect_entities(result)
    assert referenced, "dashboard references no entities"
    assert referenced <= set(entities.values())
    # The markdown template reads the recommendation sensor's attribute.
    text = json.dumps(result, ensure_ascii=False)
    assert f"state_attr('{entities['recommendation']}', 'explanation')" in text


def test_dashboard_is_a_sections_view_with_a_flow_picture() -> None:
    result = build()
    view = result["views"][0]
    assert view["type"] == "sections"
    cards = [c for s in view["sections"] for c in s["cards"]]
    picture = next(c for c in cards if c["type"] == "picture-elements")
    assert picture["image"] == "/szychtech_ems/flow_pl.svg"
    assert any(c["type"] == "gauge" for c in cards)
    assert any(c["type"] == "history-graph" for c in cards)
    assert result["title"].endswith("(symulacja)")


def test_simulation_marks_values_as_simulated_and_real_mode_does_not() -> None:
    simulated = json.dumps(build(), ensure_ascii=False)
    real = json.dumps(build(simulation=False, **ENTITIES), ensure_ascii=False)
    assert "symulowane" in simulated
    assert "symulowane" not in real
    assert "simulation" not in real  # no simulation entities in real mode


def test_picture_has_arrows_with_thresholds_for_both_directions() -> None:
    cards = [c for s in build()["views"][0]["sections"] for c in s["cards"]]
    picture = next(c for c in cards if c["type"] == "picture-elements")
    arrows = [e for e in picture["elements"] if e["type"] == "conditional"]
    conditions = [a["conditions"][0] for a in arrows]
    assert any(c.get("above") == 50 for c in conditions)  # import / charge
    assert any(c.get("below") == -50 for c in conditions)  # export / discharge
    assert all(c["condition"] == "numeric_state" for c in conditions)


def test_unknown_language_falls_back_to_english() -> None:
    assert build(language="de")["views"][0]["title"] == "Energy flow"


def test_flow_pictures_exist_for_every_language() -> None:
    for language in dashboard.LANGUAGES:
        svg = INTEGRATION / "frontend" / f"flow_{language}.svg"
        text = svg.read_text(encoding="utf-8")
        assert text.startswith("<?xml")
        assert "<script" not in text  # a static picture, never code


# --- YAML --------------------------------------------------------------------------


@pytest.mark.parametrize("language", dashboard.LANGUAGES)
@pytest.mark.parametrize("simulation", [True, False])
def test_yaml_round_trips(language: str, simulation: bool) -> None:
    options: dict[str, Any] = SIM_DEFAULT if simulation else ENTITIES
    result = build(simulation=simulation, language=language, **options)
    text = dashboard.to_yaml(result, "header line")
    assert text.startswith("# header line\n")
    assert yaml.safe_load(text) == result


@pytest.mark.parametrize(
    "value",
    [
        {"a": "true", "b": "no", "c": "12", "d": "a: b", "e": "#c", "f": "x\ny"},
        {"list": [1, 2.5, None, True, "text with spaces"]},
        {"empty": {}, "none": [], "nested": {"k": [{"x": 1, "y": [{"z": 2}]}]}},
        {"--css-var": "10px", "plain-key": "v"},
    ],
)
def test_yaml_emitter_edge_cases(value: dict[str, Any]) -> None:
    assert yaml.safe_load(dashboard.to_yaml(value)) == value


def test_yaml_emitter_rejects_nested_lists() -> None:
    with pytest.raises(ValueError, match="nested"):
        dashboard.to_yaml({"a": [[1]]})


# --- repository consistency ----------------------------------------------------------


def test_option_names_match_const() -> None:
    assert dashboard.OPT_BATTERY_CAPACITY == const.CONF_BATTERY_CAPACITY_KWH
    assert dashboard.OPT_EV_CHARGER == const.CONF_EV_CHARGER_KW
    expected = {
        const.CONF_PV_POWER_ENTITY,
        const.CONF_LOAD_POWER_ENTITY,
        const.CONF_GRID_POWER_ENTITY,
        const.CONF_BATTERY_POWER_ENTITY,
        const.CONF_BATTERY_SOC_ENTITY,
        const.CONF_EV_POWER_ENTITY,
    }
    assert set(dashboard.OPT_ENTITY_TO_FLOW) == expected
    assert (
        const.SIMULATION_DEFAULTS[const.CONF_BATTERY_CAPACITY_KWH]
        == dashboard.DEFAULT_BATTERY_KWH
    )
    assert (
        const.SIMULATION_DEFAULTS[const.CONF_EV_CHARGER_KW] == dashboard.DEFAULT_EV_KW
    )


def _script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "make_dashboard", REPO_ROOT / "scripts" / "make_dashboard.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_example_is_up_to_date() -> None:
    expected = dashboard.render(
        "Dom", simulation=True, options={}, names=NAMES, language="pl"
    )
    committed = (REPO_ROOT / "docs" / "dashboard_example.yaml").read_text(
        encoding="utf-8"
    )
    assert committed.replace("\r\n", "\n") == expected, (
        "docs/dashboard_example.yaml is stale; run: python scripts/make_dashboard.py "
        "--name Dom --mode simulation --language pl --out docs/dashboard_example.yaml"
    )


def test_script_detects_the_installation_from_a_config_dir(tmp_path: Path) -> None:
    storage = tmp_path / ".storage"
    storage.mkdir()
    entries = {
        "data": {
            "entries": [
                {"domain": "other", "title": "Nope", "data": {}, "options": {}},
                {
                    "domain": "szychtech_ems",
                    "title": "Garaż",
                    "data": {"source_mode": "ha_entities"},
                    "options": {
                        "pv_power_entity": "sensor.inverter_pv",
                        "load_power_entity": "sensor.house",
                        "battery_capacity_kwh": 0,
                    },
                },
            ]
        }
    }
    (storage / "core.config_entries").write_text(json.dumps(entries), encoding="utf-8")
    out = tmp_path / "dashboards" / "flow.yaml"

    assert _script().main(["--config", str(tmp_path), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "sensor.garaz_pv_power" in text
    assert "simulation" not in text
    assert "battery_charge" not in text  # no battery in this installation
    first = out.stat().st_mtime_ns

    # Unchanged input must not rewrite the file (a running HA reloads on change).
    assert _script().main(["--config", str(tmp_path), "--out", str(out)]) == 0
    assert out.stat().st_mtime_ns == first


def test_script_defaults_without_a_config_dir(tmp_path: Path) -> None:
    out = tmp_path / "x.yaml"
    assert _script().main(["--out", str(out)]) == 0
    assert "sensor.dom_simulation_pv_power" in out.read_text(encoding="utf-8")
    assert re.search(r"^views:", out.read_text(encoding="utf-8"), re.MULTILINE)


# --- entity registry (exact ids, any Home Assistant language) -------------------------

ENTRY_ID = "01HXYZENTRY"
# Ids as a Polish Home Assistant really created them (taken from a dev instance).
POLISH_REGISTRY = [
    (f"{ENTRY_ID}_status", "sensor.szychtech_ems_status"),
    (f"{ENTRY_ID}_recommendation", "sensor.szychtech_ems_rekomendacja"),
    (f"{ENTRY_ID}_safety_check", "sensor.szychtech_ems_kontrola_bezpieczenstwa"),
    (f"{ENTRY_ID}_strategy", "select.szychtech_ems_strategia"),
    (f"{ENTRY_ID}_reserve_soc", "number.szychtech_ems_rezerwa_baterii"),
    (f"{ENTRY_ID}_cheap_price", "number.szychtech_ems_prog_taniej_energii"),
    (f"{ENTRY_ID}_expensive_price", "number.szychtech_ems_prog_drogiej_energii"),
    (
        f"{ENTRY_ID}_recommended_battery_power",
        "sensor.szychtech_ems_zalecana_moc_baterii",
    ),
    (f"{ENTRY_ID}_simulation_pv_power", "sensor.szychtech_ems_symulacja_moc_pv"),
    (
        f"{ENTRY_ID}_simulation_load_power",
        "sensor.szychtech_ems_symulacja_zuzycie_domu",
    ),
    (f"{ENTRY_ID}_simulation_grid_power", "sensor.szychtech_ems_symulacja_moc_sieci"),
    (
        f"{ENTRY_ID}_simulation_battery_soc",
        "sensor.szychtech_ems_symulacja_naladowanie_baterii",
    ),
    (
        f"{ENTRY_ID}_simulation_simulation_status",
        "sensor.szychtech_ems_symulacja_status_symulacji",
    ),
    ("OTHERENTRY_status", "sensor.other_status"),
]


def test_ids_from_registry_maps_keys_to_the_real_ids() -> None:
    mapping = dashboard.ids_from_registry(ENTRY_ID, POLISH_REGISTRY)
    assert mapping["pv_power"] == "sensor.szychtech_ems_symulacja_moc_pv"
    assert mapping["status"] == "sensor.szychtech_ems_status"
    assert mapping["simulation_status"].endswith("status_symulacji")
    assert mapping["strategy"] == "select.szychtech_ems_strategia"
    assert "sensor.other_status" not in mapping.values()  # another entry


def test_dashboard_from_a_polish_registry_references_only_those_ids() -> None:
    mapping = dashboard.ids_from_registry(ENTRY_ID, POLISH_REGISTRY)
    result = dashboard.build_dashboard(mapping, simulation=True, language="pl")
    referenced = dashboard.collect_entities(result)
    assert referenced
    assert referenced <= set(mapping.values())
    # The name based fallback would have guessed English ids that do not exist.
    guessed = ids("SzychTech EMS")
    assert guessed["pv_power"] not in referenced
    assert guessed["recommendation"] not in referenced


def test_language_for() -> None:
    assert dashboard.language_for("pl") == "pl"
    assert dashboard.language_for("pl-PL") == "pl"
    assert dashboard.language_for("de") == "en"
    assert dashboard.language_for(None) == "en"


def test_script_prefers_the_entity_registry(tmp_path: Path) -> None:
    storage = tmp_path / ".storage"
    storage.mkdir()
    entry = {
        "entry_id": ENTRY_ID,
        "domain": "szychtech_ems",
        "title": "SzychTech EMS",
        "data": {"source_mode": "simulation"},
        "options": {},
    }
    (storage / "core.config_entries").write_text(
        json.dumps({"data": {"entries": [entry]}}), encoding="utf-8"
    )
    registry = [
        {
            "unique_id": unique_id,
            "entity_id": entity_id,
            "platform": "szychtech_ems",
            "config_entry_id": ENTRY_ID if unique_id.startswith(ENTRY_ID) else "x",
        }
        for unique_id, entity_id in POLISH_REGISTRY
    ]
    (storage / "core.entity_registry").write_text(
        json.dumps({"data": {"entities": registry}}), encoding="utf-8"
    )
    out = tmp_path / "flow.yaml"

    assert _script().main(["--config", str(tmp_path), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "sensor.szychtech_ems_symulacja_moc_pv" in text
    assert "sensor.szychtech_ems_simulation_pv_power" not in text


# --- look and clarity ---------------------------------------------------------

THEME_FILE = REPO_ROOT / "themes" / "szychtech_ems.yaml"
FRONTEND = INTEGRATION / "frontend"


def _all_cards(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for s in result["views"][0]["sections"] for c in s["cards"]]


def _picture_elements(result: dict[str, Any]) -> list[dict[str, Any]]:
    picture = next(c for c in _all_cards(result) if c["type"] == "picture-elements")
    elements: list[dict[str, Any]] = picture["elements"]
    return elements


def test_theme_matches_the_site_palette_and_the_dashboard_selects_it() -> None:
    theme = yaml.safe_load(THEME_FILE.read_text(encoding="utf-8"))
    assert list(theme) == [dashboard.THEME_NAME]
    values = theme[dashboard.THEME_NAME]
    assert values["primary-color"] == "#10e88c"  # neon green of szychtech.pl
    assert values["primary-background-color"] == "#04140d"
    assert values["ha-card-border-radius"] == "28px"
    assert "blur" in values["ha-card-backdrop-filter"]
    assert all(isinstance(v, str) for v in values.values())
    assert build()["views"][0]["theme"] == dashboard.THEME_NAME


@pytest.mark.parametrize("language", dashboard.LANGUAGES)
def test_every_overlay_and_picture_exists(language: str) -> None:
    result = build(language=language)
    images = {
        e["image"]
        for el in _picture_elements(result)
        if el["type"] == "conditional"
        for e in el["elements"]
        if e["type"] == "image"
    }
    images.add(f"{dashboard.FRONTEND_URL}/flow_{language}.svg")
    assert len(images) == 7  # base + 6 flows
    for image in images:
        path = FRONTEND / image.rsplit("/", 1)[1]
        assert path.is_file(), path
        svg = path.read_text(encoding="utf-8")
        assert 'viewBox="0 0 800 560"' in svg
        assert "<script" not in svg


def test_overlays_are_animated_and_match_the_base_canvas() -> None:
    for name in (
        "pv",
        "grid_in",
        "grid_out",
        "ev",
        "battery_in",
        "battery_out",
    ):
        svg = (FRONTEND / f"flow_{name}.svg").read_text(encoding="utf-8")
        assert "stroke-dashoffset" in svg
        assert 'repeatCount="indefinite"' in svg


def test_flow_labels_say_what_is_happening() -> None:
    """Labels carry words (import, discharging ...), not just numbers."""
    text = json.dumps(build(), ensure_ascii=False)
    for word in ("Pobór", "Oddawanie", "Ładowanie", "Rozładowanie", "Produkcja"):
        assert word in text
    english = json.dumps(build(language="en"), ensure_ascii=False)
    for word in ("Import", "Export", "Charging", "Discharging", "Production"):
        assert word in english


def _holds(condition: dict[str, Any], value: float) -> bool:
    """Home Assistant's numeric_state: above and below are strict."""
    above, below = condition.get("above"), condition.get("below")
    return (above is None or value > above) and (below is None or value < below)


def _labels_for(source: str) -> list[dict[str, Any]]:
    """Conditional labels switched by the sensor ending with ``source``."""
    return [
        el
        for el in _picture_elements(build())
        if el["type"] == "conditional"
        and el["elements"][0]["type"] == "state-label"
        and el["conditions"][0]["entity"].endswith(source)
    ]


@pytest.mark.parametrize(
    ("source", "count"),
    [
        ("simulation_battery_power", 3),
        ("simulation_grid_power", 3),
        ("ev_charging_power", 2),
    ],
)
def test_exactly_one_label_is_visible_at_any_power(source: str, count: int) -> None:
    """No gaps (label vanishing at +-50 W) and no overlaps (two labels)."""
    labels = _labels_for(source)
    assert len(labels) == count
    # Sensor values are rounded to 0.1 W: check the whole range on that grid,
    # which includes the thresholds themselves.
    for tenths in range(-60000, 60001, 1):
        power = tenths / 10
        visible = sum(_holds(el["conditions"][0], power) for el in labels)
        assert visible == 1, power


def test_key_values_have_trend_graphs_and_clear_names() -> None:
    tiles = [c for c in _all_cards(build()) if c["type"] == "tile"]
    trends = [
        t for t in tiles if t.get("features", [{}])[0].get("type") == "trend-graph"
    ]
    names = {t["name"] for t in trends}
    assert "Produkcja PV" in names
    assert "Zużycie domu" in names
    assert any("pobór" in n and "oddawanie" in n for n in names)  # sign explained
    assert any("ładowanie" in n and "rozładowanie" in n for n in names)


def test_dashboard_explains_itself() -> None:
    result = build()
    markdown = [c["content"] for c in _all_cards(result) if c["type"] == "markdown"]
    text = "\n".join(markdown)
    assert "Jak to czytać" in json.dumps(result, ensure_ascii=False)
    assert "nie steruje" in text or "nic nie jest wysyłane" in text
    assert "50 W" in text  # the arrow threshold is explained


def test_settings_have_descriptive_names() -> None:
    entities_card = next(c for c in _all_cards(build()) if c["type"] == "entities")
    names = [row["name"] for row in entities_card["entities"]]
    assert any("Rezerwa" in n for n in names)
    assert all(len(n) > 15 for n in names)  # sentences, not bare labels


def test_header_shows_status_badges() -> None:
    heading = _all_cards(build())[0]
    assert heading["type"] == "heading"
    shown = {b["entity"] for b in heading["badges"]}
    assert {"sensor.dom_status", "sensor.dom_operating_mode"} <= shown

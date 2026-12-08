"""Tests for the example dashboard (dashboard.py, scripts/make_dashboard.py)."""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree import ElementTree

import dashboard
import flow_svg
import plan_svg
import pytest
import yaml

import const
from engine.optimizer import Strategy

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = REPO_ROOT / "custom_components" / "szychtech_ems"
THEME_FILE = REPO_ROOT / "themes" / "szychtech_ems.yaml"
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


def build(
    *, simulation: bool = True, language: str = "pl", **options: Any
) -> dict[str, Any]:
    return dashboard.build_dashboard(
        ids(simulation=simulation, **options), simulation=simulation, language=language
    )


def all_cards(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for s in result["views"][0]["sections"] for c in s["cards"]]


# --- naming ----------------------------------------------------------------------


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
    assert e["flow_diagram"] == "image.dom_energy_flow_diagram"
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


# --- which entities exist --------------------------------------------------------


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
    assert "flow_diagram" in e  # the diagram adapts to what exists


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
    assert {"pv_power", "load_power", "flow_diagram"} <= minimal.keys()
    assert not {"grid_power", "battery_power", "ev_power", "battery_soc"} & (
        minimal.keys()
    )


# --- dashboard structure ---------------------------------------------------------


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


def test_dashboard_is_a_sections_view_with_the_flow_image() -> None:
    result = build()
    view = result["views"][0]
    assert view["type"] == "sections"
    cards = all_cards(result)
    wide = [c for c in pictures_of(result) if c["entity"] == WIDE_ENTITY]
    assert wide  # drawn once per screen class that uses the wide diagram
    for picture in wide:
        assert picture["fit_mode"] == "contain"  # never cropped
        assert picture["show_name"] is False
        assert picture["show_state"] is False
        # Either a fixed aspect ratio or (large screens) the height of grid rows.
        expected = f"{flow_svg.WIDTH}:{flow_svg.HEIGHT}"
        assert picture.get("aspect_ratio", expected) == expected
        assert "aspect_ratio" in picture or picture["grid_options"]["rows"] > 0
    assert any(c["type"] == "gauge" for c in cards)
    assert any(c["type"] == "history-graph" for c in cards)
    assert result["title"].endswith("(symulacja)")


WIDE_ENTITY = "image.dom_energy_flow_diagram"
PHONE_ENTITY = "image.dom_energy_flow_diagram_phone"


def pictures_of(result: dict[str, Any]) -> list[dict[str, Any]]:
    """The energy flow pictures (the plan chart is a picture of its own)."""
    return [
        c
        for c in all_cards(result)
        if c["type"] == "picture-entity" and "flow" in c["entity"]
    ]


def flow_section(result: dict[str, Any]) -> dict[str, Any]:
    return next(
        s
        for s in result["views"][0]["sections"]
        if any(c["type"] == "picture-entity" for c in s["cards"])
    )


def variants(section: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The cards of the flow section grouped by the screen class they show on."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for card in section["cards"]:
        if card["type"] == "heading":  # headings always span the section
            continue
        groups.setdefault(card["visibility"][0]["media_query"], []).append(card)
    return groups


def test_the_diagram_section_comes_first_so_it_starts_at_the_top() -> None:
    result = build()
    first = result["views"][0]["sections"][0]
    assert first == flow_section(result)
    assert first["column_span"] == 3  # large captions, nothing cramped


def test_each_screen_class_gets_exactly_one_variant_of_the_diagram() -> None:
    groups = variants(flow_section(build()))
    large = dashboard.large_screen_queries()
    assert set(groups) == {
        dashboard.PHONE_QUERY,
        dashboard.MEDIUM_QUERY,
        *(query for query, _rows in large),
    }
    # Phones: the tall diagram, everything full width.
    phone = groups[dashboard.PHONE_QUERY]
    assert phone[0]["entity"] == PHONE_ENTITY
    assert all(c["grid_options"]["columns"] == "full" for c in phone)
    # Medium screens: the wide diagram full width, legend below.
    medium = groups[dashboard.MEDIUM_QUERY]
    assert medium[0]["entity"] == WIDE_ENTITY
    assert medium[0]["aspect_ratio"] == dashboard.FLOW_ASPECT_RATIO
    assert all(c["grid_options"]["columns"] == "full" for c in medium)
    # Large screens: the wide diagram in a box of fixed height (grid rows),
    # chosen by the window height, the legend below it.
    for query, rows in large:
        cards = groups[query]
        picture = cards[0]
        assert picture["entity"] == WIDE_ENTITY
        assert "aspect_ratio" not in picture  # the height comes from the rows
        assert picture["grid_options"] == {"columns": "full", "rows": rows}
        assert all(c["grid_options"]["columns"] == "full" for c in cards[1:])
    row_counts = [rows for _query, rows in large]
    assert row_counts == sorted(set(row_counts))  # taller windows get taller boxes


def matches(query: str, width: int, height: int) -> bool:
    """Evaluate a media query made of min/max width/height conditions."""
    for part in query.split(" and "):
        found = re.fullmatch(r"\((min|max)-(width|height): (\d+)px\)", part)
        assert found, part
        kind, dimension, value = found.groups()
        actual = width if dimension == "width" else height
        if kind == "min" and actual < int(value):
            return False
        if kind == "max" and actual > int(value):
            return False
    return True


def test_screen_classes_cover_every_window_size_exactly_once() -> None:
    queries = list(variants(flow_section(build())))
    edges_w = (200, 599, 600, 601, 1099, 1100, 1101, 4000)
    edges_h = (300, 599, 600, 640, 641, 700, 701, 780, 781, 2500)
    sizes = {(w, h) for w in edges_w for h in edges_h}
    sizes |= {(w, h) for w in range(200, 3000, 37) for h in range(300, 2200, 29)}
    for width, height in sizes:
        hits = [q for q in queries if matches(q, width, height)]
        assert len(hits) == 1, (width, height, hits)


def test_the_diagram_box_fits_the_window_of_every_height_class() -> None:
    """The measured geometry: the whole diagram box must end inside the window,
    for the smallest window height of each class."""
    smallest = dashboard.MIN_WINDOW_HEIGHT_PX
    for (largest, rows), (_query, same_rows) in zip(
        dashboard.HEIGHT_CLASSES, dashboard.large_screen_queries(), strict=True
    ):
        assert rows == same_rows
        box = rows * dashboard.GRID_ROW_PX - dashboard.GRID_GAP_PX
        assert dashboard.TOP_OFFSET_PX + box <= smallest, (largest, rows)
        if largest is not None:
            smallest = largest + 1


def test_card_widths_fit_their_section_grid() -> None:
    for section in build()["views"][0]["sections"]:
        limit = dashboard.COLUMNS_PER_SPAN * section.get("column_span", 1)
        for card in section["cards"]:
            columns = card.get("grid_options", {}).get("columns", "full")
            assert columns == "full" or 0 < columns <= limit


def test_energy_tiles_have_short_readable_names() -> None:
    sections = build()["views"][0]["sections"]
    names = [
        c.get("name")
        for s in sections
        for c in s["cards"]
        if c["type"] == "tile" and "energy" in c.get("entity", "")
    ]
    assert names, "energy tiles missing"
    assert all(isinstance(n, str) and len(n) <= 24 for n in names)


def test_aspect_ratio_constant_matches_the_drawing() -> None:
    assert f"{flow_svg.WIDTH}:{flow_svg.HEIGHT}" == dashboard.FLOW_ASPECT_RATIO
    assert flow_svg.LANDSCAPE.aspect_ratio == dashboard.FLOW_ASPECT_RATIO
    assert flow_svg.PORTRAIT.aspect_ratio == dashboard.FLOW_ASPECT_RATIO_PORTRAIT


def test_phones_get_the_portrait_diagram_and_the_others_the_landscape() -> None:
    pictures = pictures_of(build())
    assert {c["entity"] for c in pictures} == {WIDE_ENTITY, PHONE_ENTITY}
    for card in pictures:
        assert card["visibility"][0]["condition"] == "screen"
        if card["entity"] == PHONE_ENTITY:
            assert card["aspect_ratio"] == dashboard.FLOW_ASPECT_RATIO_PORTRAIT
        else:  # fixed ratio, or the height of grid rows on large screens
            assert card.get("aspect_ratio", dashboard.FLOW_ASPECT_RATIO) == (
                dashboard.FLOW_ASPECT_RATIO
            )


def test_without_the_phone_entity_the_wide_diagram_is_always_shown() -> None:
    e = {k: v for k, v in ids().items() if k != "flow_diagram_portrait"}
    result = dashboard.build_dashboard(e, simulation=True, language="pl")
    pictures = pictures_of(result)
    assert len(pictures) == 1
    assert "visibility" not in pictures[0]


def test_simulation_marks_values_as_simulated_and_real_mode_does_not() -> None:
    simulated = json.dumps(build(), ensure_ascii=False)
    real = json.dumps(build(simulation=False, **ENTITIES), ensure_ascii=False)
    assert "symulowane" in simulated
    assert "symulowane" not in real
    assert "simulation" not in real  # no simulation entities in real mode


def test_unknown_language_falls_back_to_english() -> None:
    assert build(language="de")["views"][0]["title"] == "Energy flow"


def test_header_shows_status_badges() -> None:
    heading = next(
        c for c in all_cards(build()) if c["type"] == "heading" and "badges" in c
    )
    shown = {b["entity"] for b in heading["badges"]}
    assert {"sensor.dom_status", "sensor.dom_operating_mode"} <= shown


def test_key_values_have_trend_graphs_and_clear_names() -> None:
    tiles = [c for c in all_cards(build()) if c["type"] == "tile"]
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
    markdown = [c["content"] for c in all_cards(result) if c["type"] == "markdown"]
    text = "\n".join(markdown)
    assert "Jak to czytać" in json.dumps(result, ensure_ascii=False)
    assert "nie steruje" in text or "nic nie jest wysyłane" in text
    assert "Autonomia domu" in text  # the figures of the diagram are explained
    assert "autokonsumpcja PV" in text


def test_every_strategy_is_described_and_the_selected_one_marked() -> None:
    markdown = [c["content"] for c in all_cards(build()) if c["type"] == "markdown"]
    for names in ("pl", "en"):
        described = dashboard.STRATEGY_TEXTS[names]
        assert list(described) == [s.value for s in Strategy]
    for key, (name, _text) in dashboard.STRATEGY_TEXTS["pl"].items():
        card = next(c for c in markdown if c.startswith(f"### {name}"))
        assert f"'{key}') %}}" in card


@pytest.mark.parametrize(
    ("simulation", "strategy", "stop", "mode", "expected"),
    [
        (True, "market", "off", "simulated_control", "jest wymuszana na"),
        (True, "market", "on", "monitoring", "Zatrzymaj EMS"),
        (True, "market", "off", "monitoring", "tylko zaleca"),
        (True, "cost", "off", "simulated_control", "nie używa rezerwy"),
        (False, "reserve", "off", "monitoring", "w falowniku"),
    ],
)
def test_reserve_card_says_why_the_reserve_is_not_enforced(
    simulation: bool, strategy: str, stop: str, mode: str, expected: str
) -> None:
    jinja2 = pytest.importorskip("jinja2")
    entities = {
        key: f"x.{key}"
        for key in (
            "strategy",
            "manual_stop",
            "control_mode",
            "battery_soc",
            "reserve_soc",
        )
    }
    states = {
        "x.strategy": strategy,
        "x.manual_stop": stop,
        "x.control_mode": mode,
        "x.battery_soc": "20",
        "x.reserve_soc": "61",
    }
    card = dashboard.reserve_status(entities, dashboard.TEXTS["pl"], simulation)
    text = (
        jinja2.Environment()
        .from_string(card["content"])
        .render(
            states=states.__getitem__,
            is_state=lambda entity, value: states[entity] == value,
        )
    )
    assert expected in text
    assert "poniżej rezerwy" in text


def test_a_real_installation_never_mentions_the_simulation() -> None:
    text = json.dumps(build(simulation=False, language="en", **ENTITIES))
    assert "simulation" not in text


def test_comparison_table_lists_the_cheapest_first() -> None:
    jinja2 = pytest.importorskip("jinja2")
    results = {"cost": -1.5, "market": 2.0}
    attributes = {"results": results, "without_battery": 3.0}
    text = (
        jinja2.Environment()
        .from_string(dashboard._comparison_table("sensor.best", "pl"))
        .render(state_attr=lambda _entity, key: attributes[key])
    )
    assert text.index("Minimalizacja kosztów") < text.index("Ceny rynkowe")
    assert "-1.50" in text
    assert "Bez magazynu | 3.00" in text


def test_the_plan_section_is_part_of_the_dashboard() -> None:
    text = json.dumps(build(), ensure_ascii=False)
    assert "Plan na najbliższe 24 godziny" in text
    assert "Kiedy włączyć urządzenia" in text
    assert "image.dom_plan_chart" in text


def test_plan_picture_draws_the_steps_or_says_there_are_none() -> None:
    step = SimpleNamespace(
        start=datetime(2026, 6, 21, 12, tzinfo=UTC),
        battery_w=1500.0,
        soc_pct=60.0,
        import_price=1.0,
        export_price=0.4,
    )
    drawn = plan_svg.render_plan([step] * 24, "pl", 50.0)
    ElementTree.fromstring(drawn)
    assert "polyline" in drawn
    empty = plan_svg.render_plan([], "en")
    ElementTree.fromstring(empty)
    assert "No data for a plan" in empty


def test_settings_have_descriptive_names() -> None:
    entities_card = next(c for c in all_cards(build()) if c["type"] == "entities")
    names = [row["name"] for row in entities_card["entities"]]
    assert any("Rezerwa" in n for n in names)
    assert all(len(n) > 15 for n in names)  # sentences, not bare labels


# --- theme -----------------------------------------------------------------------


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


# --- YAML ------------------------------------------------------------------------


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


# --- repository consistency ------------------------------------------------------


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
    battery_default = const.SIMULATION_DEFAULTS[const.CONF_BATTERY_CAPACITY_KWH]
    assert battery_default == dashboard.DEFAULT_BATTERY_KWH
    ev_default = const.SIMULATION_DEFAULTS[const.CONF_EV_CHARGER_KW]
    assert ev_default == dashboard.DEFAULT_EV_KW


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


# --- entity registry (exact ids, any Home Assistant language) --------------------

ENTRY_ID = "01HXYZENTRY"
# Ids as a Polish Home Assistant really created them (taken from a dev instance).
POLISH_REGISTRY = [
    (f"{ENTRY_ID}_status", "sensor.szychtech_ems_status"),
    (f"{ENTRY_ID}_flow_diagram", "image.szychtech_ems_diagram_przeplywu_energii"),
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
    assert mapping["flow_diagram"] == "image.szychtech_ems_diagram_przeplywu_energii"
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
    assert "image.szychtech_ems_diagram_przeplywu_energii" in referenced
    # The name based fallback would have guessed English ids that do not exist.
    guessed = ids("SzychTech EMS")
    assert guessed["pv_power"] not in referenced
    assert guessed["flow_diagram"] not in referenced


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
    assert "image.szychtech_ems_diagram_przeplywu_energii" in text
    assert "sensor.szychtech_ems_simulation_pv_power" not in text

"""Tests for the Sankey style flow diagram (flow_svg.py)."""

from __future__ import annotations

import itertools
import xml.etree.ElementTree as ET

import flow_svg as f
import pytest

NS = "{http://www.w3.org/2000/svg}"

NOON = f.FlowInput(
    pv_w=4200,
    load_w=1300,
    grid_w=-1800,
    battery_w=1100,
    ev_w=0,
    soc_pct=64,
    has_battery=True,
    has_ev=True,
    updated="12:03:45",
    simulated=True,
)
EVENING = f.FlowInput(
    pv_w=0,
    load_w=1900,
    grid_w=2200,
    battery_w=-4500,
    ev_w=7400,
    soc_pct=41,
    has_battery=True,
    has_ev=True,
    updated="19:12:08",
)
# Everything active with the widest numbers and the longest captions.
STRESS = f.FlowInput(
    pv_w=99999,
    load_w=44444,
    grid_w=-33333,
    battery_w=22222,
    ev_w=11111,
    soc_pct=100,
    has_battery=True,
    has_ev=True,
    updated="23:59:59",
    simulated=True,
)
SCENES = {"noon": NOON, "evening": EVENING, "stress": STRESS}


def parse(svg: str) -> ET.Element:
    return ET.fromstring(svg)


def texts(svg: str) -> list[ET.Element]:
    return list(parse(svg).iter(f"{NS}text"))


def watts(flows: list[f.Flow]) -> dict[tuple[str, str], float]:
    return {(x.source, x.target): x.watts for x in flows}


# --- allocation and model ------------------------------------------------------------


def test_pv_serves_the_house_first_then_storage_then_the_grid() -> None:
    _, flows, _ = f.build_model(NOON)
    assert watts(flows) == {
        ("pv", "load"): pytest.approx(1300),
        ("pv", "bat_in"): pytest.approx(1100),
        ("pv", "grid_out"): pytest.approx(1800),
    }


def test_storage_and_grid_fill_what_pv_cannot() -> None:
    _, flows, _ = f.build_model(EVENING)
    w = watts(flows)
    assert w[("bat_out", "load")] == pytest.approx(1900)
    assert w[("bat_out", "ev")] == pytest.approx(2600)
    assert w[("grid_in", "ev")] == pytest.approx(2200)
    assert not any(s == "pv" for s, _ in w)  # no sun


@pytest.mark.parametrize("scene", list(SCENES.values()))
def test_flows_are_conserved(scene: f.FlowInput) -> None:
    """Nothing appears or disappears: used power never exceeds either side."""
    nodes, flows, _ = f.build_model(scene)
    node = {n.key: n.watts for n in nodes}
    for key in node:
        out = sum(x.watts for x in flows if x.source == key)
        into = sum(x.watts for x in flows if x.target == key)
        assert out <= node[key] + 1e-6, key
        assert into <= node[key] + 1e-6, key


def test_a_source_never_feeds_its_own_counterpart() -> None:
    _, flows, _ = f.build_model(STRESS)
    pairs = {(x.source, x.target) for x in flows}
    assert ("grid_in", "grid_out") not in pairs
    assert ("bat_out", "bat_in") not in pairs


def test_balanced_input_is_fully_covered() -> None:
    _, flows, _ = f.build_model(NOON)
    assert sum(x.watts for x in flows) == pytest.approx(4200)


def test_tiny_flows_are_not_drawn() -> None:
    data = f.FlowInput(pv_w=10, load_w=10, grid_w=0, battery_w=0, has_battery=True)
    assert f.build_model(data)[1] == []


def test_grid_is_derived_from_the_balance_when_missing() -> None:
    data = f.FlowInput(pv_w=500, load_w=2000, ev_w=0)
    _nodes, flows, grid = f.build_model(data)
    assert grid == pytest.approx(1500)
    assert watts(flows)[("grid_in", "load")] == pytest.approx(1500)
    svg = f.render_flow(data, "pl")
    assert "wyliczone" in svg  # derived values are labelled as such
    assert "derived" in f.render_flow(data, "en")


def test_nodes_follow_the_devices_that_exist() -> None:
    minimal = f.FlowInput(pv_w=1000, load_w=800)
    keys = {n.key for n in f.build_model(minimal)[0]}
    assert keys == {"pv", "grid_in", "load", "grid_out"}  # grid derived
    full = {n.key for n in f.build_model(NOON)[0]}
    assert full == {"pv", "grid_in", "bat_out", "load", "ev", "bat_in", "grid_out"}


def test_garbage_values_are_ignored() -> None:
    data = f.FlowInput(pv_w=float("nan"), load_w=float("inf"), grid_w=None)
    svg = f.render_flow(data, "pl")
    assert parse(svg) is not None
    assert "nan" not in svg.lower()
    assert "inf" not in svg.lower().replace("information", "")


# --- the drawing ---------------------------------------------------------------------


@pytest.mark.parametrize("language", ["pl", "en", "de"])
@pytest.mark.parametrize("scene", list(SCENES))
def test_output_is_valid_svg(scene: str, language: str) -> None:
    svg = f.render_flow(SCENES[scene], language)
    root = parse(svg)
    assert root.tag == f"{NS}svg"
    assert root.get("viewBox") == f"0 0 {f.WIDTH} {f.HEIGHT}"
    assert "<script" not in svg
    assert "javascript:" not in svg.lower()


def test_rendering_is_deterministic() -> None:
    assert f.render_flow(NOON, "pl") == f.render_flow(NOON, "pl")


def test_active_flows_have_ribbons_and_moving_particles() -> None:
    svg = f.render_flow(NOON, "pl")
    assert svg.count('<linearGradient id="r') == 3  # three ribbons
    assert svg.count("<animateMotion") >= 6  # at least two particles each
    assert "stroke-dashoffset" not in svg  # motion is by particles


def test_no_flow_means_no_ribbons_and_dimmed_nodes() -> None:
    idle = f.FlowInput(
        pv_w=0, load_w=0, grid_w=0, battery_w=0, ev_w=0, soc_pct=50, has_battery=True
    )
    svg = f.render_flow(idle, "pl")
    assert "<animateMotion" not in svg
    assert 'opacity="0.55"' in svg


def test_captions_say_what_is_not_happening() -> None:
    svg = f.render_flow(NOON, "pl")
    for caption in ("Brak poboru", "Nie rozładowuje", "Nie ładuje", "Ładowanie"):
        assert caption in svg
    english = f.render_flow(NOON, "en")
    for caption in ("No import", "Not discharging", "Charging", "Export"):
        assert caption in english
    assert "Spoczynek" not in svg  # no vague "idle"


def test_values_use_the_right_units_and_decimal_mark() -> None:
    assert f.fmt_power(4200, "pl") == "4,20 kW"
    assert f.fmt_power(4200, "en") == "4.20 kW"
    assert f.fmt_power(820.4, "pl") == "820 W"
    assert f.fmt_power(-1800, "pl") == "1,80 kW"  # sign is conveyed by the node
    assert f.fmt_power(0, "pl") == "0 W"
    svg = f.render_flow(NOON, "pl")
    assert "4,20 kW" in svg
    assert "1,80 kW" in svg


def test_key_figures() -> None:
    svg = f.render_flow(NOON, "pl")
    assert "100%" in svg  # nothing imported: full autonomy
    assert "57%" in svg  # 1 - 1800/4200 of the PV used on site
    assert "Oddawanie 1,80 kW" in svg  # grid balance
    evening = f.render_flow(EVENING, "pl")
    assert "Pobór 2,20 kW" in evening
    assert ">-<" in evening  # no PV: self-use is not defined


def test_badges_and_clock() -> None:
    svg = f.render_flow(NOON, "pl")
    assert "SYMULACJA" in svg
    assert "12:03:45" in svg
    assert "SYMULACJA" not in f.render_flow(EVENING, "pl")
    assert "SIMULATION" in f.render_flow(NOON, "en")


def test_battery_nodes_show_the_charge_bar() -> None:
    svg = f.render_flow(NOON, "pl")
    assert svg.count('fill="url(#eco)"') >= 2  # one bar on each battery node
    assert "64%" in svg


# --- nothing is clipped (the reason for this design) --------------------------------


def _extent(element: ET.Element) -> tuple[float, float]:
    x = float(element.get("x", "0"))
    size = float(element.get("font-size", "16"))
    spacing = float(element.get("letter-spacing", "0"))
    width = f.text_width("".join(element.itertext()), size, spacing)
    anchor = element.get("text-anchor", "start")
    if anchor == "middle":
        return x - width / 2, x + width / 2
    if anchor == "end":
        return x - width, x
    return x, x + width


LAYOUTS = list(f.LAYOUTS.values())


@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda x: x.name)
@pytest.mark.parametrize("language", ["pl", "en"])
@pytest.mark.parametrize("scene", list(SCENES))
def test_no_text_leaves_the_picture(
    scene: str, language: str, layout: f.Layout
) -> None:
    svg = f.render_flow(SCENES[scene], language, layout)
    for element in texts(svg):
        left, right = _extent(element)
        content = "".join(element.itertext())
        assert left >= layout.margin - 1, content
        assert right <= layout.width - layout.margin + 1, content


@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda x: x.name)
@pytest.mark.parametrize("language", ["pl", "en"])
@pytest.mark.parametrize("scene", list(SCENES))
def test_no_text_overflows_its_card(
    scene: str, language: str, layout: f.Layout
) -> None:
    svg = f.render_flow(SCENES[scene], language, layout)
    left_card = (layout.left_x, layout.left_x + layout.node_w)
    right_card = (layout.right_x, layout.right_x + layout.node_w)
    for element in texts(svg):
        if not layout.top <= float(element.get("y", "0")) <= layout.bottom:
            continue  # header and footer are outside the cards
        _, right = _extent(element)
        content = "".join(element.itertext())
        for start, end in (left_card, right_card):
            if start <= float(element.get("x", "0")) < end:
                assert right <= end - 8, (content, right, end)


@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda x: x.name)
def test_layout_geometry_is_consistent(layout: f.Layout) -> None:
    svg = f.render_flow(STRESS, "pl", layout)
    assert parse(svg).get("viewBox") == f"0 0 {layout.width} {layout.height}"
    assert layout.right_x - (layout.left_x + layout.node_w) >= 40  # room for ribbons
    four = f._centres(4, layout)
    assert four[0] - layout.node_h / 2 >= layout.top - 1e-6
    assert four[-1] + layout.node_h / 2 <= layout.bottom + 1e-6
    assert all(b - a >= layout.node_h for a, b in itertools.pairwise(four))


def test_portrait_texts_stay_readable_on_a_phone() -> None:
    """Scaled to a 390 px wide phone, values and captions keep a usable size."""
    scale = 390 / f.PORTRAIT.width
    svg = f.render_flow(STRESS, "pl", f.PORTRAIT)
    sizes = [float(e.get("font-size", "0")) * scale for e in texts(svg)]
    assert min(sizes) >= 9.5
    landscape = f.render_flow(STRESS, "pl", f.LANDSCAPE)
    land_scale = 390 / f.LANDSCAPE.width
    assert max(sizes) > max(
        float(e.get("font-size", "0")) * land_scale for e in texts(landscape)
    )


def test_portrait_stacks_the_key_figures_and_the_clock() -> None:
    svg = f.render_flow(NOON, "pl", f.PORTRAIT)
    for figure in ("AUTONOMIA DOMU", "AUTOKONSUMPCJA PV", "BILANS SIECI"):
        assert figure in svg
    clock = next(e for e in texts(svg) if "12:03:45" in "".join(e.itertext()))
    assert float(clock.get("y", "0")) > 60  # second header line
    assert clock.get("text-anchor") == "start"


def test_long_text_is_shrunk_to_fit() -> None:
    wide = f.fit("Oddawanie do sieci wyliczone", 17, 150)
    assert wide < 17
    assert f.text_width("Oddawanie do sieci wyliczone", wide) <= 150
    assert f.fit("OK", 17, 150) == 17  # short text keeps its size
    assert f.fit("x" * 500, 17, 10) >= 9  # never shrinks to nothing


def test_text_width_estimate_is_not_optimistic() -> None:
    """Uppercase and digits are wider than average; the estimate knows."""
    assert f.text_width("WWW", 20) > f.text_width("iii", 20) * 2
    assert f.text_width("8888", 20) > f.text_width("....", 20)
    assert f.text_width("A", 20, spacing=2) > f.text_width("A", 20)


def test_every_scene_combination_is_valid_and_contained() -> None:
    """Brute force over active/idle states of every power."""
    values = (None, 0, 40, 900, 5200, 31000)
    for pv, load, grid, battery in itertools.product(values, repeat=4):
        data = f.FlowInput(
            pv_w=pv,
            load_w=load,
            grid_w=None if grid is None else grid - 1000,
            battery_w=None if battery is None else battery - 3000,
            ev_w=3000,
            soc_pct=55,
            has_battery=True,
            has_ev=True,
            updated="00:00:00",
        )
        for layout in LAYOUTS:
            svg = f.render_flow(data, "pl", layout)
            for element in texts(svg):
                left, right = _extent(element)
                assert left >= layout.margin - 1
                assert right <= layout.width - layout.margin + 1

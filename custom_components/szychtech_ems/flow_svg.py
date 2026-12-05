"""Live energy flow diagram drawn as one SVG (Sankey style).

Sources (PV, grid, storage discharging) on the left, consumers (house, EV,
storage charging, grid export) on the right. Ribbons between them are as
thick as the power they carry and are traversed by moving particles. Cards,
numbers and captions are part of the same picture, so everything scales
together and nothing can be clipped by a card edge; every text is also fitted
to its box with a width estimate.

Standard library only and no relative imports: used by the Home Assistant
image entity, by tests and by developer scripts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from html import escape
from typing import Final


@dataclass(frozen=True, slots=True, kw_only=True)
class Layout:
    """Geometry of one variant of the drawing (offsets inside a node are
    measured from the node's top left corner)."""

    name: str
    width: int
    height: int
    margin: float
    node_w: float
    node_h: float
    top: float  # cards are drawn between top and bottom
    bottom: float
    max_ribbon: float  # thickness of the busiest node's ribbons, in px
    icon_x: float
    icon_y: float | None  # None centres the icon vertically
    icon_r: float
    icon_scale: float
    title_x: float
    title_y: float
    title_size: float
    text_x: float  # value and caption
    value_y: float
    value_size: float
    caption_y: float
    caption_size: float
    header_scale: float
    stacked_footer: bool  # key figures one per row instead of side by side
    two_line_header: bool  # clock on its own line

    @property
    def left_x(self) -> float:
        return self.margin

    @property
    def right_x(self) -> float:
        return self.width - self.margin - self.node_w

    @property
    def title_w(self) -> float:
        return self.node_w - self.title_x - 16

    @property
    def text_w(self) -> float:
        return self.node_w - self.text_x - 16

    @property
    def aspect_ratio(self) -> str:
        return f"{self.width}:{self.height}"


# Wide screens: icon left of the texts, key figures in one row.
LANDSCAPE: Final = Layout(
    name="landscape",
    width=1000,
    height=700,
    margin=20,
    node_w=290,
    node_h=116,
    top=74,
    bottom=608,
    max_ribbon=78.0,
    icon_x=48,
    icon_y=None,
    icon_r=31,
    icon_scale=1.0,
    title_x=92,
    title_y=32,
    title_size=15,
    text_x=92,
    value_y=70,
    value_size=38,
    caption_y=96,
    caption_size=16,
    header_scale=1.0,
    stacked_footer=False,
    two_line_header=False,
)

# Phones: narrower and taller, icon above a big value, figures stacked, so the
# texts stay large when the picture is scaled down to a phone's width.
PORTRAIT: Final = Layout(
    name="portrait",
    width=600,
    height=1000,
    margin=16,
    node_w=250,
    node_h=160,
    top=92,
    bottom=774,
    max_ribbon=70.0,
    icon_x=36,
    icon_y=36,
    icon_r=21,
    icon_scale=0.66,
    title_x=66,
    title_y=42,
    title_size=16,
    text_x=20,
    value_y=106,
    value_size=46,
    caption_y=136,
    caption_size=19,
    header_scale=1.15,
    stacked_footer=True,
    two_line_header=True,
)

LAYOUTS: Final = {LANDSCAPE.name: LANDSCAPE, PORTRAIT.name: PORTRAIT}

# The landscape geometry under its historical names.
WIDTH: Final = LANDSCAPE.width
HEIGHT: Final = LANDSCAPE.height
NODE_W: Final = LANDSCAPE.node_w
NODE_H: Final = LANDSCAPE.node_h
MARGIN: Final = LANDSCAPE.margin
LEFT_X: Final = LANDSCAPE.left_x
RIGHT_X: Final = LANDSCAPE.right_x
TOP: Final = LANDSCAPE.top
BOTTOM: Final = LANDSCAPE.bottom
MAX_RIBBON: Final = LANDSCAPE.max_ribbon
TEXT_X: Final = LANDSCAPE.text_x
TEXT_W: Final = LANDSCAPE.text_w

MIN_RIBBON: Final = 3.0
FLOW_THRESHOLD_W: Final = 15.0  # below this a flow is not drawn

FONT: Final = "Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
DISPLAY_FONT: Final = "'Space Grotesk', Inter, 'Segoe UI', Roboto, Arial, sans-serif"

GREEN: Final = "#10e88c"
SKY: Final = "#0ea5e9"
YELLOW: Final = "#fbbf24"
BLUE: Final = "#3b82f6"
TEXT: Final = "#e0efe6"
MUTED: Final = "#7d8f85"
PANEL: Final = "#071c13"

COLORS: Final = {
    "pv": YELLOW,
    "grid_in": BLUE,
    "bat_out": GREEN,
    "load": GREEN,
    "ev": SKY,
    "bat_in": GREEN,
    "grid_out": BLUE,
}

TEXTS: Final[dict[str, dict[str, str]]] = {
    "pl": {
        "title": "PRZEPŁYW ENERGII",
        "live": "NA ŻYWO",
        "simulation": "SYMULACJA",
        "pv": "FOTOWOLTAIKA",
        "pv_sub": "Produkcja",
        "grid": "SIEĆ",
        "grid_in": "Pobór",
        "grid_out": "Oddawanie",
        "grid_in_idle": "Brak poboru",
        "grid_out_idle": "Brak oddawania",
        "battery": "MAGAZYN",
        "bat_out": "Rozładowanie",
        "bat_in": "Ładowanie",
        "bat_out_idle": "Nie rozładowuje",
        "bat_in_idle": "Nie ładuje",
        "home": "DOM",
        "home_sub": "Zużycie",
        "ev": "SAMOCHÓD EV",
        "ev_on": "Ładowanie",
        "ev_off": "Nie ładuje",
        "autarky": "AUTONOMIA DOMU",
        "selfuse": "AUTOKONSUMPCJA PV",
        "balance": "BILANS SIECI",
        "derived": "wyliczone",
        "none": "-",
        "idle": "0 W",
    },
    "en": {
        "title": "ENERGY FLOW",
        "live": "LIVE",
        "simulation": "SIMULATION",
        "pv": "SOLAR PV",
        "pv_sub": "Production",
        "grid": "GRID",
        "grid_in": "Import",
        "grid_out": "Export",
        "grid_in_idle": "No import",
        "grid_out_idle": "No export",
        "battery": "STORAGE",
        "bat_out": "Discharging",
        "bat_in": "Charging",
        "bat_out_idle": "Not discharging",
        "bat_in_idle": "Not charging",
        "home": "HOME",
        "home_sub": "Consumption",
        "ev": "ELECTRIC CAR",
        "ev_on": "Charging",
        "ev_off": "Not charging",
        "autarky": "HOME AUTONOMY",
        "selfuse": "PV SELF-USE",
        "balance": "GRID BALANCE",
        "derived": "derived",
        "none": "-",
        "idle": "0 W",
    },
}


# --- input and model -------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class FlowInput:
    """Measured powers in W (None = unknown) with the sign conventions of the
    engine: grid + import / - export, battery + charging / - discharging."""

    pv_w: float | None = None
    load_w: float | None = None
    grid_w: float | None = None
    battery_w: float | None = None
    ev_w: float | None = None
    soc_pct: float | None = None
    has_battery: bool = False
    has_ev: bool = False
    updated: str = ""
    simulated: bool = False


@dataclass(frozen=True, slots=True)
class Flow:
    """Power carried from one source to one consumer."""

    source: str
    target: str
    watts: float


@dataclass(frozen=True, slots=True)
class Node:
    key: str
    side: str  # "L" or "R"
    watts: float
    available: bool = True


def _clean(value: float | None) -> float | None:
    if value is None or isinstance(value, bool) or not math.isfinite(value):
        return None
    return float(value)


def allocate(sources: dict[str, float], consumers: dict[str, float]) -> list[Flow]:
    """Greedy allocation of source power to consumers.

    PV serves the house first, then the car, then storage charging, then the
    grid; storage discharging and grid import fill the rest. A source never
    feeds its own counterpart (grid import to grid export, storage discharge
    to storage charge).
    """
    preference = {
        "load": ("pv", "bat_out", "grid_in"),
        "ev": ("pv", "bat_out", "grid_in"),
        "bat_in": ("pv", "grid_in"),
        "grid_out": ("pv", "bat_out"),
    }
    remaining = dict(sources)
    flows: list[Flow] = []
    for consumer in ("load", "ev", "bat_in", "grid_out"):
        need = consumers.get(consumer, 0.0)
        for source in preference[consumer]:
            if need <= 0:
                break
            take = min(need, remaining.get(source, 0.0))
            if take > FLOW_THRESHOLD_W:
                flows.append(Flow(source, consumer, take))
            if take > 0:
                remaining[source] = remaining.get(source, 0.0) - take
                need -= take
    return flows


def build_model(data: FlowInput) -> tuple[list[Node], list[Flow], float | None]:
    """Nodes, flows and the (possibly derived) grid power."""
    pv = _clean(data.pv_w)
    load = _clean(data.load_w)
    grid = _clean(data.grid_w)
    battery = _clean(data.battery_w)
    ev = _clean(data.ev_w)

    if grid is None and pv is not None and load is not None:
        grid = load + (ev or 0.0) + (battery or 0.0) - pv  # from the balance

    sources = {
        "pv": max(pv or 0.0, 0.0),
        "grid_in": max(grid or 0.0, 0.0),
        "bat_out": max(-(battery or 0.0), 0.0),
    }
    consumers = {
        "load": max(load or 0.0, 0.0),
        "ev": max(ev or 0.0, 0.0),
        "bat_in": max(battery or 0.0, 0.0),
        "grid_out": max(-(grid or 0.0), 0.0),
    }
    flows = allocate(sources, consumers)

    has_battery = data.has_battery or battery is not None
    has_ev = data.has_ev or ev is not None
    nodes: list[Node] = []
    if pv is not None:
        nodes.append(Node("pv", "L", sources["pv"]))
    if grid is not None:
        nodes.append(Node("grid_in", "L", sources["grid_in"]))
    if has_battery:
        nodes.append(Node("bat_out", "L", sources["bat_out"]))
    nodes.append(Node("load", "R", consumers["load"], load is not None))
    if has_ev:
        nodes.append(Node("ev", "R", consumers["ev"]))
    if has_battery:
        nodes.append(Node("bat_in", "R", consumers["bat_in"]))
    if grid is not None:
        nodes.append(Node("grid_out", "R", consumers["grid_out"]))
    return nodes, flows, grid


# --- text helpers ----------------------------------------------------------------

_NARROW = frozenset(" .,:;'!|il")
_WIDE = frozenset("MWmwŁ")


def text_width(text: str, size: float, spacing: float = 0.0) -> float:
    """Generous estimate of the rendered width, so fitted text never clips."""
    total = 0.0
    for char in text:
        if char in _NARROW:
            factor = 0.32
        elif char.isupper() or char in _WIDE:
            factor = 0.72
        elif char.isdigit():
            factor = 0.62
        else:
            factor = 0.58
        total += factor * size + spacing
    return total * 1.06


def fit(text: str, size: float, max_width: float, spacing: float = 0.0) -> float:
    """Largest font size (<= size) at which ``text`` fits ``max_width``."""
    while size > 9 and text_width(text, size, spacing) > max_width:
        size -= 0.5
    return size


def fmt_power(watts: float, language: str) -> str:
    """ "3,45 kW" or "820 W" (decimal comma in Polish)."""
    if abs(watts) >= 1000:
        text = f"{abs(watts) / 1000:.2f} kW"
    else:
        text = f"{abs(watts):.0f} W"
    return text.replace(".", ",") if language == "pl" else text


def fmt_percent(value: float | None, language: str) -> str:
    if value is None:
        return TEXTS[language]["none"]
    return f"{value:.0f}%"


def _text(
    x: float,
    y: float,
    content: str,
    size: float,
    *,
    fill: str = TEXT,
    weight: int = 600,
    anchor: str = "start",
    spacing: float = 0.0,
    family: str = FONT,
    max_width: float | None = None,
) -> str:
    if max_width is not None:
        size = fit(content, size, max_width, spacing)
    extra = f' letter-spacing="{spacing}"' if spacing else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}" font-family="{family}"{extra}>'
        f"{escape(content)}</text>"
    )


# --- icons (centred on 0,0, about 56 px) ---------------------------------------------


def _icon(kind: str, color: str) -> str:
    common = (
        f'stroke="{color}" stroke-width="3.2" stroke-linecap="round" '
        f'stroke-linejoin="round" fill="none"'
    )
    if kind == "pv":
        rays = "".join(
            f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}"/>'
            for a, b, c, d in (
                (0, -21, 0, -28),
                (0, 21, 0, 28),
                (-21, 0, -28, 0),
                (21, 0, 28, 0),
                (-14.8, -14.8, -19.8, -19.8),
                (14.8, 14.8, 19.8, 19.8),
                (-14.8, 14.8, -19.8, 19.8),
                (14.8, -14.8, 19.8, -19.8),
            )
        )
        return (
            f'<g {common}><circle r="11" fill="{color}" fill-opacity="0.3"/>{rays}</g>'
        )
    if kind == "grid":
        return (
            f'<g {common}><path d="M0,-25 L-12,25 M0,-25 L12,25"/>'
            '<path d="M-17,-13 L17,-13 M-10,-2 L10,-2 M-13,11 L13,11"/>'
            '<path d="M-8.5,-13 L10,-2 M8.5,-13 L-10,-2 '
            'M-10,-2 L13,11 M10,-2 L-13,11"/></g>'
        )
    if kind == "battery":
        return (
            f'<g {common}><rect x="-23" y="-13" width="42" height="26" rx="4"/>'
            '<path d="M23,-6 L23,6"/>'
            '<path d="M-14,-6 L-14,6 M-6,-6 L-6,6 M2,-6 L2,6" stroke-width="3"/></g>'
        )
    if kind == "home":
        return (
            f'<g {common}><path d="M-25,-4 L0,-27 L25,-4"/>'
            '<path d="M-18,-6 L-18,16 L18,16 L18,-6"/>'
            '<path d="M-5,16 L-5,4 L5,4 L5,16"/></g>'
        )
    return (  # ev
        f'<g {common}><path d="M-28,8 L-28,-2 Q-28,-8 -22,-8 L-15,-8 L-8,-19 '
        'L11,-19 L20,-8 L24,-8 Q28,-8 28,-2 L28,8 Z"/>'
        '<path d="M-8,-19 L-11,-8 M11,-19 L13,-8"/>'
        f'<circle cx="-16" cy="10" r="5.5" fill="{color}" fill-opacity="0.35"/>'
        f'<circle cx="16" cy="10" r="5.5" fill="{color}" fill-opacity="0.35"/></g>'
    )


ICONS: Final = {
    "pv": "pv",
    "grid_in": "grid",
    "grid_out": "grid",
    "bat_out": "battery",
    "bat_in": "battery",
    "load": "home",
    "ev": "ev",
}


# --- layout -----------------------------------------------------------------


def _centres(count: int, layout: Layout = LANDSCAPE) -> list[float]:
    """Vertical centres of ``count`` nodes spread over the drawing area."""
    top, bottom, height = layout.top, layout.bottom, layout.node_h
    if count == 1:
        return [(top + bottom) / 2]
    step = (bottom - top - height) / (count - 1)
    return [top + height / 2 + i * step for i in range(count)]


def _caption(key: str, watts: float, soc: float | None, t: dict[str, str]) -> str:
    """Short state in words under the value."""
    active = watts > FLOW_THRESHOLD_W
    if key == "pv":
        return t["pv_sub"]
    if key == "load":
        return t["home_sub"]
    if key == "ev":
        return t["ev_on"] if active else t["ev_off"]
    # Grid and storage appear on both sides: an inactive node names exactly
    # what is not happening ("Not discharging"), never a vague "idle".
    word = t[key] if active else t[f"{key}_idle"]
    if key.startswith("bat") and soc is not None:
        return f"{word} · {soc:.0f}%"
    return word


_TITLES: Final = {
    "pv": "pv",
    "grid_in": "grid",
    "grid_out": "grid",
    "bat_out": "battery",
    "bat_in": "battery",
    "load": "home",
    "ev": "ev",
}


def _node(
    node: Node,
    cy: float,
    language: str,
    soc: float | None,
    derived: bool,
    layout: Layout = LANDSCAPE,
) -> str:
    t = TEXTS[language]
    lay = layout
    x = lay.left_x if node.side == "L" else lay.right_x
    y = cy - lay.node_h / 2
    icon_cx = x + lay.icon_x
    icon_cy = cy if lay.icon_y is None else y + lay.icon_y
    color = COLORS[node.key]
    active = node.watts > FLOW_THRESHOLD_W
    opacity = 1.0 if active else 0.55
    title = t[_TITLES[node.key]]
    value = fmt_power(node.watts, language) if node.available else t["none"]
    caption = _caption(node.key, node.watts, soc, t)
    if derived and node.key in ("grid_in", "grid_out"):
        caption = f"{caption} · {t['derived']}"
    parts = [
        f'<g opacity="{opacity}">',
        f'<rect x="{x}" y="{y:.1f}" width="{lay.node_w}" height="{lay.node_h}" '
        f'rx="24" fill="{PANEL}" fill-opacity="0.82" stroke="{color}" '
        f'stroke-opacity="0.55" stroke-width="1.6"/>',
        f'<rect x="{x}" y="{y + 24:.1f}" width="4" height="{lay.node_h - 48}" '
        f'rx="2" fill="{color}"/>',
        f'<circle cx="{icon_cx}" cy="{icon_cy:.1f}" r="{lay.icon_r}" '
        f'fill="{color}" fill-opacity="0.12" stroke="{color}" stroke-opacity="0.6"/>',
        f'<g transform="translate({icon_cx},{icon_cy:.1f}) '
        f'scale({lay.icon_scale})">{_icon(ICONS[node.key], color)}</g>',
        _text(
            x + lay.title_x,
            y + lay.title_y,
            title,
            lay.title_size,
            fill=MUTED,
            weight=700,
            spacing=1.8,
            max_width=lay.title_w,
        ),
        _text(
            x + lay.text_x,
            y + lay.value_y,
            value,
            lay.value_size,
            weight=700,
            family=DISPLAY_FONT,
            max_width=lay.text_w,
        ),
        _text(
            x + lay.text_x,
            y + lay.caption_y,
            caption,
            lay.caption_size,
            fill=color,
            weight=600,
            max_width=lay.text_w,
        ),
    ]
    if node.key in ("bat_out", "bat_in") and soc is not None:
        width = lay.text_w
        bar_y = y + lay.node_h - 13
        parts.append(
            f'<rect x="{x + lay.text_x}" y="{bar_y:.1f}" width="{width}" '
            f'height="5" rx="2.5" fill="#ffffff" fill-opacity="0.1"/>'
        )
        parts.append(
            f'<rect x="{x + lay.text_x}" y="{bar_y:.1f}" '
            f'width="{width * max(min(soc, 100), 0) / 100:.1f}" height="5" rx="2.5" '
            f'fill="url(#eco)"/>'
        )
    parts.append("</g>")
    return "".join(parts)


def _ribbon(
    index: int,
    flow: Flow,
    y0: float,
    y1: float,
    thickness: float,
    layout: Layout = LANDSCAPE,
) -> tuple[str, str, str]:
    """Gradient definition, ribbon and moving particles of one flow."""
    x0, x1 = layout.left_x + layout.node_w, layout.right_x
    xm = (x0 + x1) / 2
    top0, bottom0 = y0 - thickness / 2, y0 + thickness / 2
    top1, bottom1 = y1 - thickness / 2, y1 + thickness / 2
    path = (
        f"M{x0},{top0:.1f} C{xm},{top0:.1f} {xm},{top1:.1f} {x1},{top1:.1f} "
        f"L{x1},{bottom1:.1f} C{xm},{bottom1:.1f} {xm},{bottom0:.1f} "
        f"{x0},{bottom0:.1f} Z"
    )
    source, target = COLORS[flow.source], COLORS[flow.target]
    gradient = (
        f'<linearGradient id="r{index}" gradientUnits="userSpaceOnUse" '
        f'x1="{x0}" y1="0" x2="{x1}" y2="0">'
        f'<stop offset="0" stop-color="{source}"/>'
        f'<stop offset="1" stop-color="{target}"/></linearGradient>'
    )
    ribbon = (
        f'<path d="{path}" fill="url(#r{index})" fill-opacity="0.5" '
        f'stroke="url(#r{index})" stroke-opacity="0.85" stroke-width="1"/>'
    )
    centre = f"M{x0},{y0:.1f} C{xm},{y0:.1f} {xm},{y1:.1f} {x1},{y1:.1f}"
    count = 2 + int(min(thickness, 40) // 10)
    duration = 5.0
    particles = "".join(
        f'<circle r="3.4" fill="#ffffff" fill-opacity="0.9">'
        f'<animateMotion dur="{duration}s" begin="-{duration * n / count:.2f}s" '
        f'repeatCount="indefinite" path="{centre}"/></circle>'
        for n in range(count)
    )
    return gradient, ribbon, particles


def _pill(x: float, y: float, width: float, label: str, value: str, color: str) -> str:
    return (
        f'<rect x="{x:.1f}" y="{y}" width="{width:.1f}" height="58" rx="29" '
        f'fill="{PANEL}" fill-opacity="0.7" stroke="{GREEN}" stroke-opacity="0.22"/>'
        + _text(
            x + width / 2,
            y + 23,
            label,
            13,
            fill=MUTED,
            weight=700,
            anchor="middle",
            spacing=1.6,
            max_width=width - 40,
        )
        + _text(
            x + width / 2,
            y + 48,
            value,
            25,
            fill=color,
            weight=700,
            anchor="middle",
            family=DISPLAY_FONT,
            max_width=width - 40,
        )
    )


def _row(x: float, y: float, width: float, label: str, value: str, color: str) -> str:
    """A key figure as one full-width row: label left, value right."""
    half = width / 2
    return (
        f'<rect x="{x:.1f}" y="{y}" width="{width:.1f}" height="{ROW_H}" '
        f'rx="{ROW_H / 2}" fill="{PANEL}" fill-opacity="0.7" stroke="{GREEN}" '
        f'stroke-opacity="0.22"/>'
        + _text(
            x + 26,
            y + 35,
            label,
            16,
            fill=MUTED,
            weight=700,
            spacing=1.6,
            max_width=half - 10,
        )
        + _text(
            x + width - 26,
            y + 38,
            value,
            28,
            fill=color,
            weight=700,
            anchor="end",
            family=DISPLAY_FONT,
            max_width=half - 60,
        )
    )


ROW_H: Final = 56
ROW_GAP: Final = 10


def render_flow(
    data: FlowInput, language: str = "pl", layout: Layout = LANDSCAPE
) -> str:
    """The complete diagram as an SVG document."""
    lay = layout
    language = language if language in TEXTS else "en"
    t = TEXTS[language]
    nodes, flows, grid = build_model(data)
    derived = _clean(data.grid_w) is None and grid is not None
    soc = _clean(data.soc_pct)

    left = [n for n in nodes if n.side == "L"]
    right = [n for n in nodes if n.side == "R"]
    centre: dict[str, float] = {}
    for column in (left, right):
        for node, cy in zip(column, _centres(len(column), lay), strict=True):
            centre[node.key] = cy

    # Scale: the busiest node's ribbons stack to MAX_RIBBON px.
    totals: dict[str, float] = {}
    for flow in flows:
        totals[flow.source] = totals.get(flow.source, 0.0) + flow.watts
        totals[flow.target] = totals.get(flow.target, 0.0) + flow.watts
    scale = lay.max_ribbon / max(max(totals.values(), default=1.0), 1.0)

    # Stack ribbons within each node, ordered by the other end to avoid crossings.
    cursor: dict[str, float] = {
        key: centre[key] - totals[key] * scale / 2 for key in totals if key in centre
    }
    attach: dict[tuple[str, int], float] = {}
    ordered = sorted(enumerate(flows), key=lambda item: centre[item[1].target])
    for index, flow in ordered:  # source side, ordered by target height
        thickness = max(flow.watts * scale, MIN_RIBBON)
        attach[(flow.source, index)] = cursor[flow.source] + thickness / 2
        cursor[flow.source] += thickness
    cursor = {
        key: centre[key] - totals[key] * scale / 2 for key in totals if key in centre
    }
    for index, flow in sorted(
        enumerate(flows), key=lambda item: centre[item[1].source]
    ):
        thickness = max(flow.watts * scale, MIN_RIBBON)
        attach[(flow.target, index)] = cursor[flow.target] + thickness / 2
        cursor[flow.target] += thickness

    defs = [
        f'<linearGradient id="eco" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{GREEN}"/><stop offset="1" stop-color="{SKY}"/>'
        f"</linearGradient>",
        '<filter id="glow" x="-100%" y="-100%" width="300%" height="300%">'
        '<feGaussianBlur stdDeviation="2.2" result="b"/>'
        '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>'
        "</filter>",
    ]
    ribbons: list[str] = []
    particles: list[str] = []
    for index, flow in enumerate(flows):
        thickness = max(flow.watts * scale, MIN_RIBBON)
        gradient, ribbon, dots = _ribbon(
            index,
            flow,
            attach[(flow.source, index)],
            attach[(flow.target, index)],
            thickness,
            lay,
        )
        defs.append(gradient)
        ribbons.append(ribbon)
        particles.append(dots)

    # Header.
    k = lay.header_scale
    title_size, badge_size, live_size = 18 * k, 13 * k, 15 * k
    header = [
        _text(
            lay.margin + 4,
            38,
            t["title"],
            title_size,
            fill=MUTED,
            weight=700,
            spacing=3.2,
        )
    ]
    badge_x = lay.margin + 4 + text_width(t["title"], title_size, 3.2) + 20
    if data.simulated:
        label = t["simulation"]
        width = text_width(label, badge_size, 1.6) + 28
        height = 28 * k
        header.append(
            f'<rect x="{badge_x:.1f}" y="{38 - 20 * k:.1f}" width="{width:.1f}" '
            f'height="{height:.1f}" rx="{height / 2:.1f}" fill="{YELLOW}" '
            f'fill-opacity="0.14" stroke="{YELLOW}" stroke-opacity="0.6"/>'
            + _text(
                badge_x + width / 2,
                38 - 20 * k + height / 2 + badge_size * 0.36,
                label,
                badge_size,
                fill=YELLOW,
                weight=700,
                anchor="middle",
                spacing=1.6,
            )
        )
    live = f"{t['live']} · {data.updated}" if data.updated else t["live"]
    live_width = text_width(live, live_size, 2)
    if lay.two_line_header:  # clock on its own line, left aligned
        dot_x, live_x, live_y, anchor = lay.margin + 10, lay.margin + 26, 74, "start"
    else:
        live_x, live_y, anchor = lay.width - lay.margin - 4, 37, "end"
        dot_x = live_x - live_width - 16
    header.append(
        _text(
            live_x,
            live_y,
            live,
            live_size,
            fill=MUTED,
            weight=700,
            anchor=anchor,
            spacing=2,
        )
    )
    header.append(
        f'<circle cx="{dot_x:.1f}" cy="{live_y - live_size * 0.4:.1f}" r="5" '
        f'fill="{GREEN}" filter="url(#glow)"><animate attributeName="opacity" '
        f'values="1;0.25;1" dur="2s" repeatCount="indefinite"/></circle>'
    )

    # Footer: derived key figures.
    pv = max(_clean(data.pv_w) or 0.0, 0.0)
    imported = max(grid or 0.0, 0.0)
    exported = max(-(grid or 0.0), 0.0)
    battery_in = max(_clean(data.battery_w) or 0.0, 0.0)
    consumption = (
        max(_clean(data.load_w) or 0.0, 0.0)
        + max(_clean(data.ev_w) or 0.0, 0.0)
        + battery_in
    )
    autarky = (
        max(0.0, min(100.0, (1 - imported / consumption) * 100))
        if consumption > FLOW_THRESHOLD_W
        else None
    )
    selfuse = (
        max(0.0, min(100.0, (1 - exported / pv) * 100))
        if pv > FLOW_THRESHOLD_W
        else None
    )
    if grid is None:
        balance = t["none"]
    elif abs(grid) <= FLOW_THRESHOLD_W:
        balance = t["idle"]
    else:
        word = t["grid_in"] if grid > 0 else t["grid_out"]
        balance = f"{word} {fmt_power(grid, language)}"
    figures = (
        (t["autarky"], fmt_percent(autarky, language), GREEN),
        (t["selfuse"], fmt_percent(selfuse, language), YELLOW),
        (t["balance"], balance, BLUE),
    )
    if lay.stacked_footer:
        row_w = lay.width - 2 * lay.margin
        y = lay.height - lay.margin - 3 * ROW_H - 2 * ROW_GAP
        footer = [
            _row(lay.margin, y + i * (ROW_H + ROW_GAP), row_w, *figure)
            for i, figure in enumerate(figures)
        ]
    else:
        pill_w = (lay.width - 2 * lay.margin - 2 * 14) / 3
        y = lay.height - 70
        footer = [
            _pill(lay.margin + i * (pill_w + 14), y, pill_w, *figure)
            for i, figure in enumerate(figures)
        ]

    nodes_svg = [
        _node(node, centre[node.key], language, soc, derived, lay) for node in nodes
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {lay.width} {lay.height}" '
        f'width="{lay.width}" height="{lay.height}" font-family="{FONT}">'
        f"<title>SzychTech EMS - {escape(t['title'].lower())}</title>"
        f"<defs>{''.join(defs)}</defs>"
        + "".join(ribbons)
        + f'<g filter="url(#glow)">{"".join(particles)}</g>'
        + "".join(nodes_svg)
        + "".join(header)
        + "".join(footer)
        + "</svg>"
    )

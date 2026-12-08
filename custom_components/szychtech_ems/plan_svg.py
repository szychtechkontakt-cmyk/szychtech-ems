"""The 24 hour plan as an SVG picture (no Home Assistant imports).

Three panels share the hour axis: the battery's charge, its power (charging up,
discharging down) and the prices. Each panel has one scale of its own.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from html import escape
from typing import Final, Protocol


class PlanStep(Protocol):
    """What the picture needs of ``engine.planner.PlanStep``."""

    @property
    def start(self) -> datetime: ...
    @property
    def battery_w(self) -> float: ...
    @property
    def soc_pct(self) -> float: ...
    @property
    def import_price(self) -> float: ...
    @property
    def export_price(self) -> float: ...


WIDTH: Final = 1000
HEIGHT: Final = 600
LEFT: Final = 70
RIGHT: Final = 20

GREEN: Final = "#10e88c"
SKY: Final = "#0ea5e9"
YELLOW: Final = "#fbbf24"
TEXT: Final = "#e0efe6"
MUTED: Final = "#7d8f85"
PANEL: Final = "#071c13"
GRID: Final = "#1c3a2c"

TEXTS: Final = {
    "pl": {
        "title": "Plan na najbliższe godziny",
        "soc": "Naładowanie magazynu (%)",
        "power": "Moc magazynu (kW): w górę ładowanie, w dół rozładowanie",
        "price": "Cena za kWh: zakup (linia ciągła), sprzedaż (przerywana)",
        "empty": "Brak danych do planu",
    },
    "en": {
        "title": "Plan for the coming hours",
        "soc": "Storage charge (%)",
        "power": "Storage power (kW): up charging, down discharging",
        "price": "Price per kWh: buy (solid), sell (dashed)",
        "empty": "No data for a plan",
    },
}


def _text(
    x: float,
    y: float,
    value: str,
    *,
    size: int = 15,
    fill: str = MUTED,
    anchor: str = "start",
) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
        f'text-anchor="{anchor}">{escape(value)}</text>'
    )


def _line(x1: float, y1: float, x2: float, y2: float, stroke: str = GRID) -> str:
    return (
        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
        f'stroke="{stroke}" stroke-width="1"/>'
    )


def _step_path(
    values: Sequence[float], x: list[float], width: float, y: Callable[[float], float]
) -> str:
    parts = []
    for index, value in enumerate(values):
        command = "M" if index == 0 else "L"
        parts.append(f"{command}{x[index]:.1f} {y(value):.1f}")
        parts.append(f"L{x[index] + width:.1f} {y(value):.1f}")
    return " ".join(parts)


def render_plan(
    steps: Sequence[PlanStep], language: str, start_soc: float | None = None
) -> str:
    """The picture of ``steps``; a note instead when there are none."""
    t = TEXTS.get(language, TEXTS["en"])
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        'font-family="system-ui, sans-serif">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" rx="18" fill="{PANEL}"/>',
        _text(LEFT, 34, t["title"], size=22, fill=TEXT),
    ]
    if not steps:
        out.append(_text(WIDTH / 2, HEIGHT / 2, t["empty"], size=20, anchor="middle"))
        out.append("</svg>")
        return "".join(out)

    column = (WIDTH - LEFT - RIGHT) / len(steps)
    x = [LEFT + index * column for index in range(len(steps))]
    right = WIDTH - RIGHT

    # Charge of the battery, 0 to 100 %.
    top, height = 78.0, 130.0

    def y_soc(value: float) -> float:
        return top + height * (1 - value / 100)

    out.append(_text(LEFT, top - 12, t["soc"], fill=TEXT))
    for level in (0, 50, 100):
        out.append(_line(LEFT, y_soc(level), right, y_soc(level)))
        out.append(_text(LEFT - 8, y_soc(level) + 5, str(level), anchor="end"))
    points = [] if start_soc is None else [f"{LEFT:.1f},{y_soc(start_soc):.1f}"]
    points += [
        f"{x[i] + column:.1f},{y_soc(step.soc_pct):.1f}" for i, step in enumerate(steps)
    ]
    out.append(
        f'<polyline points="{" ".join(points)}" fill="none" stroke="{GREEN}" '
        'stroke-width="3"/>'
    )

    # Battery power: bars around a zero line.
    top, height = 262.0, 130.0
    peak = max(max(abs(s.battery_w) for s in steps) / 1000, 0.5)
    zero = top + height / 2
    out.append(_text(LEFT, top - 12, t["power"], fill=TEXT))
    for value in (peak, 0.0, -peak):
        y = zero - value / peak * height / 2
        out.append(_line(LEFT, y, right, y))
        out.append(_text(LEFT - 8, y + 5, f"{value:.1f}", anchor="end"))
    for i, step in enumerate(steps):
        size = abs(step.battery_w) / 1000 / peak * height / 2
        if size < 0.5:
            continue
        charging = step.battery_w > 0
        out.append(
            f'<rect x="{x[i] + column * 0.12:.1f}" '
            f'y="{zero - size if charging else zero:.1f}" '
            f'width="{column * 0.76:.1f}" height="{size:.1f}" rx="2" '
            f'fill="{GREEN if charging else SKY}"/>'
        )

    # Prices.
    top, height = 446.0, 110.0
    buy = [s.import_price for s in steps]
    sell = [s.export_price for s in steps]
    high = max(max(buy), max(sell), 0.1)
    low = min(min(buy), min(sell), 0.0)

    def y_price(value: float) -> float:
        return top + height * (1 - (value - low) / (high - low))

    out.append(_text(LEFT, top - 12, t["price"], fill=TEXT))
    for value in (high, (high + low) / 2, low):
        out.append(_line(LEFT, y_price(value), right, y_price(value)))
        out.append(_text(LEFT - 8, y_price(value) + 5, f"{value:.2f}", anchor="end"))
    for values, colour, dash in ((buy, YELLOW, ""), (sell, SKY, "6 4")):
        out.append(
            f'<path d="{_step_path(values, x, column, y_price)}" fill="none" '
            f'stroke="{colour}" stroke-width="2.5" stroke-dasharray="{dash}"/>'
        )

    # Hours, every third one.
    for i, step in enumerate(steps):
        if step.start.hour % 3 == 0:
            out.append(_line(x[i], 78, x[i], 556))
            out.append(_text(x[i], 580, f"{step.start.hour:02d}:00", anchor="middle"))
    out.append("</svg>")
    return "".join(out)

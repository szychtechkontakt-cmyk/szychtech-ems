"""Market prices (the Polish RCE) and the buy and sell price model.

RCE (Rynkowa Cena Energii) is published by PSE for every quarter of an hour
in PLN per MWh, the day before (the next day appears in the afternoon). This
module is pure: it parses rows already downloaded, holds them as a curve and
turns them into the prices the optimiser needs. Downloading is done by the
integration (``rce.py``).

Prices of the EMS are in currency per kWh. The curve itself stays in PLN per
MWh, as published.

Sale: the energy is credited at the RCE (times a factor, for example for fees),
never below zero. Purchase: either a fixed price (the tariff) or the RCE plus a
markup for distribution and fees (dynamic tariffs).
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from enum import StrEnum
from typing import Final
from urllib.parse import quote

from .models import InvalidDataError

RCE_API_BASE: Final = "https://api.raporty.pse.pl/api/rce-pln"
SLOT: Final = timedelta(minutes=15)
HOUR: Final = timedelta(hours=1)

# Sanity bounds of a published price, PLN per MWh. Real values are far inside.
MIN_PLAUSIBLE_MWH: Final = -10_000.0
MAX_PLAUSIBLE_MWH: Final = 100_000.0

# A window this close to the best price counts as "the peak".
PEAK_TOLERANCE: Final = 0.95
# Below this share of cheaper hours ahead, the price now counts as cheap.
CHEAP_RANK: Final = 0.25


class PriceDataError(InvalidDataError):
    """Published price data (or a price setting) could not be used."""


def rce_query_url(first_day: date, last_day: date) -> str:
    """Query for the RCE of the business days ``first_day`` to ``last_day``."""
    condition = (
        f"business_date ge '{first_day:%Y-%m-%d}' "
        f"and business_date le '{last_day:%Y-%m-%d}'"
    )
    return f"{RCE_API_BASE}?$filter={quote(condition, safe='')}&$orderby=dtime_utc"


@dataclass(frozen=True, slots=True)
class PricePoint:
    """The RCE for one quarter of an hour."""

    start: datetime  # timezone-aware, UTC
    pln_per_mwh: float

    @property
    def end(self) -> datetime:
        return self.start + SLOT


@dataclass(frozen=True, slots=True)
class HourPrice:
    """Average RCE of one full hour (hours start on whole UTC hours, which
    are whole local hours in every European time zone with a whole offset)."""

    start: datetime
    pln_per_mwh: float


def parse_rce(rows: Iterable[Mapping[str, object]]) -> list[PricePoint]:
    """Price points from the rows of the PSE ``rce-pln`` report.

    A row's ``dtime_utc`` is the END of its quarter of an hour. Rows that are
    malformed or implausible are skipped; if nothing usable is left the data
    is refused, so a broken answer can never become a price.
    """
    points: dict[datetime, float] = {}
    for row in rows:
        try:
            end = datetime.strptime(str(row["dtime_utc"]), "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=UTC
            )
            price = float(str(row["rce_pln"]))
            start = end - SLOT
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if not math.isfinite(price):
            continue
        if not MIN_PLAUSIBLE_MWH <= price <= MAX_PLAUSIBLE_MWH:
            continue
        points[start] = price
    if not points:
        raise PriceDataError("no usable price rows")
    return [PricePoint(start, price) for start, price in sorted(points.items())]


class PriceCurve:
    """Prices over time, looked up by moment."""

    def __init__(self, points: Sequence[PricePoint], fetched_at: datetime) -> None:
        if not points:
            raise PriceDataError("a price curve needs at least one point")
        if fetched_at.tzinfo is None:
            raise PriceDataError("fetched_at must be timezone-aware")
        self._points = tuple(sorted(points, key=lambda p: p.start))
        self._starts = [p.start for p in self._points]
        self.fetched_at = fetched_at

    @property
    def start(self) -> datetime:
        return self._points[0].start

    @property
    def end(self) -> datetime:
        """End of the last known quarter of an hour."""
        return self._points[-1].end

    def __len__(self) -> int:
        return len(self._points)

    def point_at(self, when: datetime) -> PricePoint | None:
        index = bisect.bisect_right(self._starts, when) - 1
        if index < 0:
            return None
        point = self._points[index]
        return point if when < point.end else None

    def mwh_at(self, when: datetime) -> float | None:
        point = self.point_at(when)
        return None if point is None else point.pln_per_mwh

    def covers(self, when: datetime) -> bool:
        return self.point_at(when) is not None

    def hourly(self, start: datetime, hours: int) -> list[HourPrice]:
        """Average price of each of ``hours`` hours from the hour of ``start``;
        hours without any data are left out."""
        first = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        result: list[HourPrice] = []
        for step in range(hours):
            begin = first + step * HOUR
            low = bisect.bisect_left(self._starts, begin)
            high = bisect.bisect_left(self._starts, begin + HOUR)
            prices = [p.pln_per_mwh for p in self._points[low:high]]
            if prices:
                result.append(HourPrice(begin, sum(prices) / len(prices)))
        return result


class BuyMode(StrEnum):
    FIXED = "fixed"  # purchase at the tariff price
    RCE_PLUS_MARKUP = "rce_plus_markup"  # dynamic tariff: RCE plus fees


class TariffMode(StrEnum):
    """How the fixed purchase price varies over the day."""

    FLAT = "flat"  # one price all day
    TWO_ZONE = "two_zone"  # cheap hours and dear hours (for example G12)
    TWO_ZONE_WEEKEND = "two_zone_weekend"  # as above, weekends all cheap (G12w)


def parse_hours(text: str) -> tuple[tuple[int, int], ...]:
    """Hour ranges such as "22-6,13-15" (local hours; a range may wrap midnight).

    A range runs from its start hour up to, not including, its end hour.
    """
    ranges: list[tuple[int, int]] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        pieces = part.split("-")
        if len(pieces) != 2 or not all(p.strip().isdigit() for p in pieces):
            raise PriceDataError(f"hours must look like 22-6,13-15, got {text!r}")
        start, end = int(pieces[0]), int(pieces[1])
        if not (0 <= start <= 23 and 0 <= end <= 24) or start == end:
            raise PriceDataError(f"invalid hour range {part!r}")
        ranges.append((start, end))
    if not ranges:
        raise PriceDataError("at least one cheap hour range is required")
    return tuple(ranges)


def in_hours(ranges: Sequence[tuple[int, int]], hour: int) -> bool:
    for start, end in ranges:
        if start < end:
            if start <= hour < end:
                return True
        elif hour >= start or hour < end:  # wraps midnight
            return True
    return False


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceModel:
    """How market prices and the tariff become the EMS's buy and sell prices
    (per kWh)."""

    buy_mode: BuyMode = BuyMode.FIXED
    buy_markup_per_kwh: float = 0.45
    sell_factor: float = 1.0
    min_spread_per_kwh: float = 0.15
    # Cost of wearing the battery out by one kWh of throughput; added to the
    # spread of every operation that cycles the battery.
    cycle_cost_per_kwh: float = 0.10
    tariff_mode: TariffMode = TariffMode.FLAT
    zone_cheap_per_kwh: float = 0.45
    zone_dear_per_kwh: float = 0.95
    zone_cheap_hours: str = "22-6,13-15"

    def __post_init__(self) -> None:
        for name in (
            "buy_markup_per_kwh",
            "sell_factor",
            "min_spread_per_kwh",
            "cycle_cost_per_kwh",
            "zone_cheap_per_kwh",
            "zone_dear_per_kwh",
        ):
            if not math.isfinite(getattr(self, name)):
                raise PriceDataError(f"{name} must be a finite number")
        if self.buy_markup_per_kwh < 0:
            raise PriceDataError("buy_markup_per_kwh must not be negative")
        if not 0 < self.sell_factor <= 3:
            raise PriceDataError("sell_factor must be above 0 and at most 3")
        if self.min_spread_per_kwh < 0 or self.cycle_cost_per_kwh < 0:
            raise PriceDataError("spread and cycle cost must not be negative")
        if self.zone_cheap_per_kwh > self.zone_dear_per_kwh:
            raise PriceDataError("the cheap zone must not cost more than the dear zone")
        parse_hours(self.zone_cheap_hours)  # refuses nonsense early

    def sell(self, pln_per_mwh: float) -> float:
        """Credit for a kWh sold; a non-positive RCE earns nothing."""
        return max(pln_per_mwh, 0.0) / 1000.0 * self.sell_factor

    def zone_price(self, local: datetime) -> float | None:
        """Tariff price of the zone ``local`` falls in; None for a flat tariff."""
        if self.tariff_mode is TariffMode.FLAT:
            return None
        weekend = local.weekday() >= 5
        if self.tariff_mode is TariffMode.TWO_ZONE_WEEKEND and weekend:
            return self.zone_cheap_per_kwh
        cheap = in_hours(parse_hours(self.zone_cheap_hours), local.hour)
        return self.zone_cheap_per_kwh if cheap else self.zone_dear_per_kwh

    def zone_thresholds(
        self, round_trip_efficiency: float
    ) -> tuple[float | None, float] | None:
        """Cheap and expensive thresholds of the cost rules under a zone tariff.

        A zone tariff has only two prices, so they are the thresholds. The cheap
        one is None when charging from the grid would not pay for the battery's
        losses, its wear and the minimum spread. None for a flat tariff or two
        equal prices: the user's own thresholds apply then.
        """
        cheap, dear = self.zone_cheap_per_kwh, self.zone_dear_per_kwh
        if self.tariff_mode is TariffMode.FLAT or cheap >= dear:
            return None
        gain = dear * round_trip_efficiency - cheap
        pays = gain >= self.min_spread_per_kwh + self.cycle_cost_per_kwh
        return (cheap if pays else None), dear

    def fixed_price(self, base_per_kwh: float | None, local: datetime) -> float | None:
        """The fixed purchase price at ``local``: the tariff zone if one is set,
        otherwise the base price (configured or read from a sensor)."""
        zone = self.zone_price(local)
        return zone if zone is not None else base_per_kwh

    def buy(self, pln_per_mwh: float, fixed_per_kwh: float | None) -> float | None:
        """Price of a kWh bought; None when it cannot be known (fixed price
        missing)."""
        if self.buy_mode is BuyMode.FIXED:
            return fixed_per_kwh
        return pln_per_mwh / 1000.0 + self.buy_markup_per_kwh


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceOutlook:
    """Prices now and for the coming hours, as the optimiser sees them.

    ``export_*`` are credits per kWh sold, ``import_*`` costs per kWh bought.
    The ``later`` tuples cover the whole hours after the current one that the
    curve knows (up to the horizon).
    """

    at: datetime
    export_now: float
    export_raw_mwh: float  # the RCE now before the "never below zero" rule
    import_now: float | None
    export_later: tuple[float, ...]
    import_later: tuple[float, ...]
    min_spread: float
    cycle_cost: float = 0.0

    @property
    def cycle_spread(self) -> float:
        """The spread an operation that cycles the battery has to beat."""
        return self.min_spread + self.cycle_cost

    @property
    def max_export_window(self) -> float:
        return max((self.export_now, *self.export_later))

    def _imports(self) -> tuple[float, ...]:
        now = () if self.import_now is None else (self.import_now,)
        return (*self.import_later, *now)

    @property
    def max_import_later(self) -> float | None:
        values = self._imports()
        return max(values) if values else None

    @property
    def min_import_later(self) -> float | None:
        values = self._imports()
        return min(values) if values else None

    @property
    def export_is_peak(self) -> bool:
        """The price now is at or very near the best of the window."""
        best = self.max_export_window
        return best > 0 and self.export_now >= PEAK_TOLERANCE * best

    @property
    def import_is_cheap(self) -> bool:
        """At most a quarter of the hours ahead are cheaper than now."""
        if self.import_now is None or not self.import_later:
            return False
        cheaper = sum(1 for price in self.import_later if price < self.import_now)
        return cheaper / len(self.import_later) <= CHEAP_RANK


def build_outlook(
    curve: PriceCurve,
    model: PriceModel,
    now: datetime,
    fixed_import_per_kwh: float | None,
    horizon_hours: int = 24,
    tz: tzinfo = UTC,
) -> PriceOutlook | None:
    """Outlook at ``now``, or None when the curve does not cover ``now``.

    ``tz`` is the local time zone: tariff zones are local hours.
    """
    raw_now = curve.mwh_at(now)
    if raw_now is None:
        return None
    next_hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0) + HOUR
    later = curve.hourly(next_hour, horizon_hours)
    export_later = tuple(model.sell(h.pln_per_mwh) for h in later)
    import_later = tuple(
        price
        for h in later
        if (
            price := model.buy(
                h.pln_per_mwh,
                model.fixed_price(fixed_import_per_kwh, h.start.astimezone(tz)),
            )
        )
        is not None
    )
    fixed_now = model.fixed_price(fixed_import_per_kwh, now.astimezone(tz))
    return PriceOutlook(
        at=now,
        export_now=model.sell(raw_now),
        export_raw_mwh=raw_now,
        import_now=model.buy(raw_now, fixed_now),
        export_later=export_later,
        import_later=import_later,
        min_spread=model.min_spread_per_kwh,
        cycle_cost=model.cycle_cost_per_kwh,
    )


def extreme_hours(
    hours: Sequence[HourPrice], count: int = 3
) -> tuple[list[HourPrice], list[HourPrice]]:
    """The cheapest and the most expensive ``count`` hours, each in time order."""
    ranked = sorted(hours, key=lambda h: h.pln_per_mwh)
    cheapest = sorted(ranked[:count], key=lambda h: h.start)
    priciest = sorted(ranked[-count:], key=lambda h: h.start) if ranked else []
    return cheapest, priciest

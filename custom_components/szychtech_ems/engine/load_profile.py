"""Expected household consumption from its own history.

The profile is the average power of each hour of the day, separately for working
days and weekends. An hour is only trusted after a few different days; without
that the profile says nothing rather than guessing.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

MIN_DAYS: Final = 3


@dataclass(frozen=True, slots=True)
class LoadProfile:
    by_kind: dict[tuple[bool, int], float]  # (weekend, hour) -> W
    by_hour: dict[int, float]  # hour -> W, any day
    days: int  # different days the history covers

    def power_w(self, when: datetime) -> float | None:
        """Expected power in the hour of ``when`` (local time), or None."""
        weekend = when.weekday() >= 5
        value = self.by_kind.get((weekend, when.hour))
        return value if value is not None else self.by_hour.get(when.hour)


def build_profile(samples: Iterable[tuple[datetime, float]]) -> LoadProfile:
    """Profile from (local hour start, mean power in W) samples. Negative and
    non-finite values are dropped."""
    kinds: dict[tuple[bool, int], list[float]] = {}
    hours: dict[int, list[float]] = {}
    kind_days: dict[tuple[bool, int], set[date]] = {}
    hour_days: dict[int, set[date]] = {}
    days: set[date] = set()
    for when, watts in samples:
        if not math.isfinite(watts) or watts < 0:
            continue
        kind = (when.weekday() >= 5, when.hour)
        kinds.setdefault(kind, []).append(watts)
        hours.setdefault(when.hour, []).append(watts)
        kind_days.setdefault(kind, set()).add(when.date())
        hour_days.setdefault(when.hour, set()).add(when.date())
        days.add(when.date())
    # Two weekend days are enough: more would need three weeks of history.
    return LoadProfile(
        by_kind={
            kind: sum(values) / len(values)
            for kind, values in kinds.items()
            if len(kind_days[kind]) >= (2 if kind[0] else MIN_DAYS)
        },
        by_hour={
            hour: sum(values) / len(values)
            for hour, values in hours.items()
            if len(hour_days[hour]) >= MIN_DAYS
        },
        days=len(days),
    )

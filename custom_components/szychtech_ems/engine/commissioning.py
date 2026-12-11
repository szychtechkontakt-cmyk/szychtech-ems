"""Commissioning check: does the data from the real sensors make sense?

The first days on a real installation are the riskiest for a recommendation
engine, because the usual faults are quiet ones: a grid sensor with the
opposite sign, a battery power that counts the other way round, a sensor that
froze, a value in W that is really kW. Nothing crashes, the advice is simply
wrong. This module watches the readings for a while and says what looks off,
in plain words, before anyone trusts the recommendations.

It only reads. It never changes a setting and has no Home Assistant imports.

The main tool is the power balance of the data model::

    pv + grid == load + ev + battery

With correct signs it holds within a few percent. A flipped sign breaks it in
a recognisable way, so each suspected flip is tried on the recorded samples and
reported only when it clearly explains the mismatch better than the data as it
is. Everything is judged on a median over many samples, so single spikes (a
kettle, a cloud) do not trigger anything.
"""

from __future__ import annotations

import statistics
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Final

from .models import BatterySpec, EnergySnapshot, GridLimits, Quantity

# How long the samples are kept and how many are needed to judge anything.
WINDOW: Final = timedelta(hours=3)
MAX_SAMPLES: Final = 720
MIN_SAMPLES: Final = 20
MIN_SPAN: Final = timedelta(minutes=10)

# Balance: the median mismatch must stay below this share of the typical flow.
BALANCE_TOLERANCE: Final = 0.15
# A flipped sign must cut the mismatch to at most this share of the current one.
FLIP_GAIN: Final = 0.5
# Below this typical power (W) the balance says nothing (the house is asleep).
MIN_ACTIVITY_W: Final = 150.0
# Mismatch smaller than this (W) is measurement noise whatever the flows are.
NOISE_FLOOR_W: Final = 60.0

# State of charge against the integrated battery power.
SOC_MIN_EXPECTED_PCT: Final = 4.0
SOC_MIN_SPAN: Final = timedelta(minutes=30)

# A sensor with exactly the same non-zero value this long is considered frozen.
FROZEN_AFTER: Final = timedelta(minutes=20)
FROZEN_MIN_SAMPLES: Final = 10
FROZEN_QUANTITIES: Final = (Quantity.LOAD_POWER, Quantity.GRID_POWER)

# A home sensor beyond these is almost certainly in the wrong unit.
IMPLAUSIBLE_HOME_W: Final = 30_000.0
IMPLAUSIBLE_LIMIT_FACTOR: Final = 3.0

POWER_QUANTITIES: Final = (
    Quantity.PV_POWER,
    Quantity.LOAD_POWER,
    Quantity.GRID_POWER,
    Quantity.BATTERY_POWER,
    Quantity.EV_POWER,
)


class Verdict(StrEnum):
    """Overall result of the check."""

    COLLECTING = "collecting"  # not enough data yet
    OK = "ok"
    WARNING = "warning"  # something is probably off
    PROBLEM = "problem"  # the advice should not be trusted


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    PROBLEM = "problem"


class FindingCode(StrEnum):
    """What the check found; the entities turn these into text."""

    FLIP_GRID = "flip_grid"
    FLIP_BATTERY = "flip_battery"
    FLIP_BOTH = "flip_both"
    BALANCE_MISMATCH = "balance_mismatch"
    SOC_CONTRADICTS_POWER = "soc_contradicts_power"
    STALE_SENSOR = "stale_sensor"
    FROZEN_SENSOR = "frozen_sensor"
    IMPLAUSIBLE_POWER = "implausible_power"
    MISSING_SENSOR = "missing_sensor"


SEVERITY: Final[dict[FindingCode, Severity]] = {
    FindingCode.FLIP_GRID: Severity.PROBLEM,
    FindingCode.FLIP_BATTERY: Severity.PROBLEM,
    FindingCode.FLIP_BOTH: Severity.PROBLEM,
    FindingCode.BALANCE_MISMATCH: Severity.WARNING,
    FindingCode.SOC_CONTRADICTS_POWER: Severity.PROBLEM,
    FindingCode.STALE_SENSOR: Severity.WARNING,
    FindingCode.FROZEN_SENSOR: Severity.WARNING,
    FindingCode.IMPLAUSIBLE_POWER: Severity.PROBLEM,
    FindingCode.MISSING_SENSOR: Severity.INFO,
}


@dataclass(frozen=True, slots=True)
class Finding:
    """One thing the check noticed."""

    code: FindingCode
    severity: Severity
    # The sensor concerned, if one: a Quantity value such as "grid_power".
    subject: str | None = None
    # Numbers behind the finding, for the text and for the diagnostics.
    detail: Mapping[str, float | str] | None = None


@dataclass(frozen=True, slots=True)
class CommissioningReport:
    verdict: Verdict
    findings: tuple[Finding, ...]
    samples: int
    span: timedelta
    # Median power mismatch (W) of the balance as it is now, if it was judged.
    balance_mismatch_w: float | None = None


@dataclass(frozen=True, slots=True)
class _Sample:
    at: datetime
    powers: Mapping[Quantity, float]
    soc: float | None


def _median_abs(values: list[float]) -> float:
    return statistics.median(abs(v) for v in values)


class CommissioningMonitor:
    """Collects samples of the live readings and evaluates them on demand."""

    def __init__(self) -> None:
        self._samples: deque[_Sample] = deque(maxlen=MAX_SAMPLES)

    def reset(self) -> None:
        self._samples.clear()

    def add(self, snapshot: EnergySnapshot, max_age: timedelta) -> None:
        """Record the fresh readings of a snapshot."""
        powers = {
            q: v
            for q in POWER_QUANTITIES
            if (v := snapshot.fresh_value(q, max_age)) is not None
        }
        soc = snapshot.fresh_value(Quantity.BATTERY_SOC, max_age)
        if not powers and soc is None:
            return
        self._samples.append(_Sample(snapshot.taken_at, powers, soc))
        horizon = snapshot.taken_at - WINDOW
        while self._samples and self._samples[0].at < horizon:
            self._samples.popleft()

    # --- evaluation ----------------------------------------------------------

    def evaluate(
        self,
        snapshot: EnergySnapshot | None,
        *,
        configured: frozenset[Quantity],
        max_age: timedelta,
        battery: BatterySpec | None = None,
        grid: GridLimits | None = None,
    ) -> CommissioningReport:
        """What looks wrong with the readings recorded so far."""
        samples = list(self._samples)
        span = samples[-1].at - samples[0].at if len(samples) > 1 else timedelta(0)
        findings: list[Finding] = []
        findings.extend(_missing(configured, battery))
        if snapshot is not None:
            findings.extend(_stale(snapshot, configured, max_age))
        findings.extend(_implausible(samples, battery, grid))

        enough = len(samples) >= MIN_SAMPLES and span >= MIN_SPAN
        mismatch: float | None = None
        if enough:
            balance_findings, mismatch = _check_balance(samples)
            findings.extend(balance_findings)
            findings.extend(_check_soc(samples, battery))
            findings.extend(_frozen(samples))

        findings = _dedupe(findings)
        verdict = _verdict(findings, enough)
        return CommissioningReport(
            verdict=verdict,
            findings=tuple(findings),
            samples=len(samples),
            span=span,
            balance_mismatch_w=mismatch,
        )


# --- the individual checks ---------------------------------------------------


def _finding(
    code: FindingCode,
    subject: Quantity | None = None,
    **detail: float | str,
) -> Finding:
    return Finding(
        code=code,
        severity=SEVERITY[code],
        subject=subject.value if subject is not None else None,
        detail=detail or None,
    )


def _missing(
    configured: frozenset[Quantity], battery: BatterySpec | None
) -> list[Finding]:
    """Sensors the advice depends on that are not configured."""
    wanted = [Quantity.PV_POWER, Quantity.GRID_POWER, Quantity.LOAD_POWER]
    if battery is not None:
        wanted += [Quantity.BATTERY_POWER, Quantity.BATTERY_SOC]
    return [
        _finding(FindingCode.MISSING_SENSOR, q) for q in wanted if q not in configured
    ]


def _stale(
    snapshot: EnergySnapshot, configured: frozenset[Quantity], max_age: timedelta
) -> list[Finding]:
    """Configured sensors whose last report is older than ``max_age``."""
    findings = []
    for quantity in sorted(snapshot.stale(max_age), key=lambda q: q.value):
        if quantity not in configured:
            continue
        reading = snapshot.readings[quantity]
        age = (snapshot.taken_at - reading.measured_at).total_seconds()
        findings.append(_finding(FindingCode.STALE_SENSOR, quantity, age_s=round(age)))
    return findings


def _implausible(
    samples: list[_Sample], battery: BatterySpec | None, grid: GridLimits | None
) -> list[Finding]:
    """Powers far beyond what a home or the configured limits allow."""
    findings = []
    for quantity in POWER_QUANTITIES:
        values = [s.powers[quantity] for s in samples if quantity in s.powers]
        if not values:
            continue
        peak = max(abs(v) for v in values)
        limit = IMPLAUSIBLE_HOME_W
        if quantity is Quantity.GRID_POWER and grid is not None:
            cap = max(grid.max_import_w or 0.0, grid.max_export_w or 0.0)
            if cap > 0:
                limit = min(limit, cap * IMPLAUSIBLE_LIMIT_FACTOR)
        if quantity is Quantity.BATTERY_POWER and battery is not None:
            cap = max(battery.max_charge_w, battery.max_discharge_w)
            if cap > 0:
                limit = min(limit, cap * IMPLAUSIBLE_LIMIT_FACTOR)
        if peak > limit:
            findings.append(
                _finding(
                    FindingCode.IMPLAUSIBLE_POWER,
                    quantity,
                    peak_w=round(peak),
                    limit_w=round(limit),
                )
            )
    return findings


def _residuals(
    samples: list[_Sample], grid_sign: float, battery_sign: float
) -> tuple[list[float], list[float]]:
    """Balance mismatch (W) and total flow (W) per complete sample.

    A sample is complete when it has PV, grid and load; battery and EV power
    count as 0 when the installation has none (a missing battery reading is
    only taken as 0 if no sample of the window has one).
    """
    mismatches: list[float] = []
    flows: list[float] = []
    for s in samples:
        p = s.powers
        if Quantity.PV_POWER not in p or Quantity.GRID_POWER not in p:
            continue
        if Quantity.LOAD_POWER not in p:
            continue
        battery = p.get(Quantity.BATTERY_POWER, 0.0)
        ev = p.get(Quantity.EV_POWER, 0.0)
        supply = p[Quantity.PV_POWER] + grid_sign * p[Quantity.GRID_POWER]
        demand = p[Quantity.LOAD_POWER] + ev + battery_sign * battery
        mismatches.append(supply - demand)
        flows.append(max(p[Quantity.PV_POWER], p[Quantity.LOAD_POWER], abs(battery)))
    return mismatches, flows


def _check_balance(samples: list[_Sample]) -> tuple[list[Finding], float | None]:
    """Compare the balance as it is with every single and double sign flip."""
    base, flows = _residuals(samples, 1.0, 1.0)
    if len(base) < MIN_SAMPLES:
        return [], None
    typical = statistics.median(flows)
    if typical < MIN_ACTIVITY_W:
        return [], None

    def score(grid_sign: float, battery_sign: float) -> float:
        residuals, _ = _residuals(samples, grid_sign, battery_sign)
        return _median_abs(residuals)

    current = score(1.0, 1.0)
    allowed = max(NOISE_FLOOR_W, BALANCE_TOLERANCE * typical)
    if current <= allowed:
        return [], current

    has_battery = any(Quantity.BATTERY_POWER in s.powers for s in samples)
    trials = {
        FindingCode.FLIP_GRID: score(-1.0, 1.0),
    }
    if has_battery:
        trials[FindingCode.FLIP_BATTERY] = score(1.0, -1.0)
        trials[FindingCode.FLIP_BOTH] = score(-1.0, -1.0)
    code, best = min(trials.items(), key=lambda item: item[1])
    if best <= allowed and best <= FLIP_GAIN * current:
        subject = {
            FindingCode.FLIP_GRID: Quantity.GRID_POWER,
            FindingCode.FLIP_BATTERY: Quantity.BATTERY_POWER,
            FindingCode.FLIP_BOTH: None,
        }[code]
        return [
            _finding(code, subject, mismatch_w=round(current), after_w=round(best))
        ], current
    return [
        _finding(
            FindingCode.BALANCE_MISMATCH,
            None,
            mismatch_w=round(current),
            allowed_w=round(allowed),
        )
    ], current


def _check_soc(samples: list[_Sample], battery: BatterySpec | None) -> list[Finding]:
    """The state of charge must move the way the battery power says.

    Integrates the battery power over the window and compares the expected
    change of charge with the real one. Only a clear contradiction (the charge
    moved the other way by a clear margin) is reported, because efficiency and
    the unseen losses make small differences normal.
    """
    if battery is None or battery.capacity_wh <= 0:
        return []
    points = [
        s for s in samples if Quantity.BATTERY_POWER in s.powers and s.soc is not None
    ]
    if len(points) < MIN_SAMPLES:
        return []
    span = points[-1].at - points[0].at
    if span < SOC_MIN_SPAN:
        return []
    energy_wh = 0.0
    for before, after in pairwise(points):
        hours = (after.at - before.at).total_seconds() / 3600.0
        if hours <= 0 or hours > 0.25:  # a gap in the data: do not integrate it
            continue
        energy_wh += before.powers[Quantity.BATTERY_POWER] * hours
    expected = energy_wh / battery.capacity_wh * 100.0
    actual = points[-1].soc - points[0].soc  # type: ignore[operator]
    if abs(expected) < SOC_MIN_EXPECTED_PCT:
        return []
    if actual * expected < 0 and abs(actual) >= SOC_MIN_EXPECTED_PCT / 2:
        return [
            _finding(
                FindingCode.SOC_CONTRADICTS_POWER,
                Quantity.BATTERY_SOC,
                expected_pct=round(expected, 1),
                actual_pct=round(actual, 1),
            )
        ]
    return []


def _frozen(samples: list[_Sample]) -> list[Finding]:
    """Load or grid power stuck on one non-zero value for a long time."""
    findings = []
    for quantity in FROZEN_QUANTITIES:
        values = [(s.at, s.powers[quantity]) for s in samples if quantity in s.powers]
        if len(values) < FROZEN_MIN_SAMPLES:
            continue
        last_at, last_value = values[-1]
        if abs(last_value) < 1.0:
            continue
        since = last_at
        for at, value in reversed(values):
            if value != last_value:
                break
            since = at
        if last_at - since >= FROZEN_AFTER:
            findings.append(
                _finding(
                    FindingCode.FROZEN_SENSOR,
                    quantity,
                    value_w=round(last_value),
                    minutes=round((last_at - since).total_seconds() / 60),
                )
            )
    return findings


# --- result ------------------------------------------------------------------


def _dedupe(findings: list[Finding]) -> list[Finding]:
    """One finding per (code, subject), most severe first."""
    seen: set[tuple[FindingCode, str | None]] = set()
    unique = []
    for finding in findings:
        key = (finding.code, finding.subject)
        if key not in seen:
            seen.add(key)
            unique.append(finding)
    order = {Severity.PROBLEM: 0, Severity.WARNING: 1, Severity.INFO: 2}
    return sorted(unique, key=lambda f: order[f.severity])


def _verdict(findings: list[Finding], enough: bool) -> Verdict:
    severities = {f.severity for f in findings}
    if Severity.PROBLEM in severities:
        return Verdict.PROBLEM
    if Severity.WARNING in severities:
        return Verdict.WARNING
    if not enough:
        return Verdict.COLLECTING
    return Verdict.OK


# --- text --------------------------------------------------------------------

_SENSOR_NAMES: Final[dict[str, dict[str, str]]] = {
    "pl": {
        "pv_power": "moc PV",
        "load_power": "moc domu",
        "grid_power": "moc sieci",
        "battery_power": "moc baterii",
        "battery_soc": "stan naładowania",
        "ev_power": "moc ładowarki auta",
    },
    "en": {
        "pv_power": "PV power",
        "load_power": "home load",
        "grid_power": "grid power",
        "battery_power": "battery power",
        "battery_soc": "state of charge",
        "ev_power": "EV charger power",
    },
}

_TEXTS: Final[dict[str, dict[FindingCode, str]]] = {
    "pl": {
        FindingCode.FLIP_GRID: (
            "Znak mocy sieci wygląda na odwrócony: po jego zmianie bilans "
            "mocy zgadza się (rozbieżność spada z {mismatch_w} W do "
            "{after_w} W). Zmień w ustawieniach integracji opcję "
            '"Sensor sieci pokazuje oddawanie jako wartość dodatnią" na '
            "przeciwną."
        ),
        FindingCode.FLIP_BATTERY: (
            "Znak mocy baterii wygląda na odwrócony: po jego zmianie bilans "
            "mocy zgadza się (rozbieżność spada z {mismatch_w} W do "
            "{after_w} W). Zmień w ustawieniach integracji opcję "
            '"Sensor baterii pokazuje rozładowanie jako wartość dodatnią" '
            "na przeciwną."
        ),
        FindingCode.FLIP_BOTH: (
            "Znaki mocy sieci i baterii wyglądają na odwrócone: po zmianie "
            "obu bilans mocy zgadza się (rozbieżność spada z {mismatch_w} W "
            "do {after_w} W). Zmień na przeciwne obie opcje znaku (sieci i "
            "baterii) w ustawieniach integracji."
        ),
        FindingCode.BALANCE_MISMATCH: (
            "Bilans mocy się nie zgadza (mediana rozbieżności {mismatch_w} W, "
            "dopuszczalne około {allowed_w} W) i żadna zmiana znaku tego nie "
            "tłumaczy. Sprawdź, czy czujnik mocy domu nie pomija ładowarki "
            "auta albo falownika, i czy wszystkie czujniki mają dobre "
            "jednostki."
        ),
        FindingCode.SOC_CONTRADICTS_POWER: (
            "Stan naładowania zmienia się przeciwnie, niż wynika z mocy "
            "baterii (oczekiwano {expected_pct} punktu proc., jest "
            "{actual_pct}). Sprawdź znak mocy baterii i czujnik stanu "
            "naładowania."
        ),
        FindingCode.STALE_SENSOR: (
            "Czujnik ({sensor}) nie zgłasza się od {age_s} s. EMS nie użyje "
            "jego odczytu."
        ),
        FindingCode.FROZEN_SENSOR: (
            "Czujnik ({sensor}) pokazuje bez zmian {value_w} W od około "
            "{minutes} min. Prawdopodobnie zawiesił się."
        ),
        FindingCode.IMPLAUSIBLE_POWER: (
            "Czujnik ({sensor}) pokazał {peak_w} W, a rozsądna granica to "
            "{limit_w} W. Najpewniej jest w złych jednostkach (na przykład "
            "mW zamiast W)."
        ),
        FindingCode.MISSING_SENSOR: (
            "Nie ustawiono czujnika: {sensor}. Rekomendacje będą mniej "
            "dokładne albo niemożliwe."
        ),
    },
    "en": {
        FindingCode.FLIP_GRID: (
            "The grid power sign looks reversed: flipping it makes the power "
            "balance hold (the mismatch falls from {mismatch_w} W to "
            '{after_w} W). Switch the integration option "Grid sensor shows '
            'export as positive" to the opposite setting.'
        ),
        FindingCode.FLIP_BATTERY: (
            "The battery power sign looks reversed: flipping it makes the "
            "power balance hold (the mismatch falls from {mismatch_w} W to "
            '{after_w} W). Switch the integration option "Battery sensor '
            'shows discharging as positive" to the opposite setting.'
        ),
        FindingCode.FLIP_BOTH: (
            "The grid and battery power signs both look reversed: flipping "
            "both makes the power balance hold (the mismatch falls from "
            "{mismatch_w} W to {after_w} W). Switch both sign options (grid "
            "and battery) in the integration to the opposite setting."
        ),
        FindingCode.BALANCE_MISMATCH: (
            "The power balance does not hold (median mismatch {mismatch_w} W, "
            "about {allowed_w} W is acceptable) and no sign flip explains "
            "it. Check that the home load sensor does not leave out the EV "
            "charger or the inverter, and that every sensor has the right "
            "unit."
        ),
        FindingCode.SOC_CONTRADICTS_POWER: (
            "The state of charge moves against what the battery power says "
            "(expected {expected_pct} points, got {actual_pct}). Check the "
            "battery power sign and the state of charge sensor."
        ),
        FindingCode.STALE_SENSOR: (
            "The sensor ({sensor}) has not reported for {age_s} s. The EMS "
            "will not use its reading."
        ),
        FindingCode.FROZEN_SENSOR: (
            "The sensor ({sensor}) has shown {value_w} W unchanged for about "
            "{minutes} min. It has probably frozen."
        ),
        FindingCode.IMPLAUSIBLE_POWER: (
            "The sensor ({sensor}) showed {peak_w} W, where a sane limit is "
            "{limit_w} W. It is most likely in the wrong unit (for example "
            "mW instead of W)."
        ),
        FindingCode.MISSING_SENSOR: (
            "No sensor set for: {sensor}. Recommendations will be less "
            "accurate or impossible."
        ),
    },
}


def explain_finding(finding: Finding, language: str = "en") -> str:
    """The finding in words, in ``language`` (falls back to English)."""
    lang = language.split("-")[0].lower()
    if lang not in _TEXTS:
        lang = "en"
    subject = finding.subject or ""
    sensor = _SENSOR_NAMES[lang].get(subject, subject)
    params: dict[str, float | str] = {"sensor": sensor}
    params.update(finding.detail or {})
    return _TEXTS[lang][finding.code].format(**params)

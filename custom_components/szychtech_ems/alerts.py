"""Alerts and the recommendation log.

Two kinds of events leave the EMS for the rest of Home Assistant:

* ``szychtech_ems_recommendation``: the main recommendation changed. These
  make a log of what the EMS would have done, visible in the Logbook, which is
  what you want while you compare its advice with reality.
* ``szychtech_ems_alert``: something worth knowing: tomorrow's price peak, a
  price feed that has been failing for an hour, a sensor that has been silent
  for ten minutes. Use the event in an automation (for example to push a
  notification to your phone). When "Notifications" is on, an alert also
  appears as a persistent notification in Home Assistant.

Each alert is raised once and cleared when its cause is gone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine.commissioning import Severity, explain_finding
from .engine.models import InvalidDataError

if TYPE_CHECKING:
    from .coordinator import EmsData

EVENT_RECOMMENDATION: Final = f"{DOMAIN}_recommendation"
EVENT_ALERT: Final = f"{DOMAIN}_alert"

RCE_ERROR_AFTER: Final = timedelta(hours=1)
DATA_PROBLEM_AFTER: Final = timedelta(minutes=10)
INSTALLATION_PROBLEM_AFTER: Final = timedelta(hours=1)

TEXTS: Final[dict[str, dict[str, str]]] = {
    "pl": {
        "price_peak_tomorrow.title": "SzychTech EMS: szczyt cen jutro",
        "price_peak_tomorrow.message": (
            "Jutro najwyższa cena sprzedaży to około {price:.2f} zł/kWh o "
            "godzinie {hour}. Warto mieć wtedy naładowany magazyn."
        ),
        "rce_error.title": "SzychTech EMS: brak cen RCE",
        "rce_error.message": (
            "Nie udaje się pobrać cen RCE od ponad godziny ({error}). EMS "
            "działa dalej jak przy autokonsumpcji."
        ),
        "data_problem.title": "SzychTech EMS: problem z danymi",
        "data_problem.message": (
            "Czujniki nie dostarczają użytecznych danych od ponad 10 minut: "
            "{sensors}. EMS nie wyda rekomendacji na ich podstawie."
        ),
        "installation_problem.title": "SzychTech EMS: dane z czujników są podejrzane",
        "installation_problem.message": (
            "Kontrola instalacji znalazła problem, który trwa od ponad "
            "godziny. Nie ufaj rekomendacjom, dopóki go nie poprawisz. "
            "{details}"
        ),
    },
    "en": {
        "price_peak_tomorrow.title": "SzychTech EMS: price peak tomorrow",
        "price_peak_tomorrow.message": (
            "Tomorrow the highest sale price is about {price:.2f}/kWh at "
            "{hour}. It is worth having the battery charged then."
        ),
        "rce_error.title": "SzychTech EMS: no RCE prices",
        "rce_error.message": (
            "The RCE prices could not be downloaded for over an hour "
            "({error}). The EMS keeps working like self-consumption."
        ),
        "data_problem.title": "SzychTech EMS: data problem",
        "data_problem.message": (
            "Sensors have given no usable data for over 10 minutes: {sensors}. "
            "The EMS will not advise on their basis."
        ),
        "installation_problem.title": "SzychTech EMS: sensor data looks wrong",
        "installation_problem.message": (
            "The installation check has found a problem that has lasted "
            "over an hour. Do not trust the recommendations until it is "
            "fixed. {details}"
        ),
    },
}


@dataclass(frozen=True, slots=True, kw_only=True)
class AlertSettings:
    """When to alert and whether to show persistent notifications."""

    price_per_kwh: float = 1.5  # alert when tomorrow's best sale price reaches it
    notify: bool = True  # show persistent notifications (events are always sent)

    def __post_init__(self) -> None:
        if not math.isfinite(self.price_per_kwh) or self.price_per_kwh < 0:
            raise InvalidDataError("price_per_kwh must be a number of at least 0")


def _text(language: str, key: str, **params: Any) -> str:
    texts = TEXTS.get(language.split("-")[0].lower(), TEXTS["en"])
    return texts[key].format(**params)


class AlertCenter:
    """Raises and clears the alerts of one installation."""

    def __init__(self, hass: HomeAssistant, entry_id: str, name: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._name = name
        self._since: dict[str, datetime] = {}  # when a condition started
        self._raised: set[str] = set()
        self._last_reason: str | None = None

    # --- recommendation log ---------------------------------------------------

    def log_recommendation(self, data: EmsData, language: str) -> None:
        """Fire an event when the main recommendation changes."""
        plan = data.plan
        primary = plan.primary if plan is not None else None
        reason = primary.reason.value if primary is not None else None
        previous, self._last_reason = self._last_reason, reason
        if previous is None or reason is None or reason == previous or plan is None:
            return
        assert primary is not None
        self._hass.bus.async_fire(
            EVENT_RECOMMENDATION,
            {
                "entry_id": self._entry_id,
                "name": self._name,
                "reason": reason,
                "explanation": primary.explain(language),
                "battery_setpoint_w": plan.battery_setpoint_w,
            },
        )

    # --- alerts ---------------------------------------------------------------

    def process(
        self, data: EmsData, settings: AlertSettings, now: datetime, language: str
    ) -> None:
        """Evaluate every alert condition after an update."""
        prices = data.prices
        self._timed(
            "rce_error",
            prices is not None and prices.state == "error",
            RCE_ERROR_AFTER,
            now,
            settings,
            language,
            {"error": (prices.error if prices else None) or "?"},
        )
        sensors = ", ".join(sorted(data.data_issues))
        self._timed(
            "data_problem",
            bool(data.data_issues),
            DATA_PROBLEM_AFTER,
            now,
            settings,
            language,
            {"sensors": sensors},
        )
        report = data.commissioning
        problems = (
            [f for f in report.findings if f.severity is Severity.PROBLEM]
            if report is not None
            else []
        )
        self._timed(
            "installation_problem",
            bool(problems),
            INSTALLATION_PROBLEM_AFTER,
            now,
            settings,
            language,
            {"details": " ".join(explain_finding(f, language) for f in problems)},
        )
        if (
            prices is not None
            and prices.state == "ok"
            and prices.tomorrow_peak_sell is not None
            and prices.tomorrow_peak_hour is not None
            and prices.tomorrow_peak_sell >= settings.price_per_kwh
        ):
            local = dt_util.as_local(prices.tomorrow_peak_hour.start)
            key = f"price_peak_tomorrow_{local.date().isoformat()}"
            self._raise(
                key,
                "price_peak_tomorrow",
                settings,
                language,
                {"price": prices.tomorrow_peak_sell, "hour": f"{local:%H:%M}"},
            )

    def _timed(
        self,
        kind: str,
        active: bool,
        after: timedelta,
        now: datetime,
        settings: AlertSettings,
        language: str,
        params: dict[str, Any],
    ) -> None:
        """An alert for a condition that must last ``after`` before it counts."""
        if not active:
            self._since.pop(kind, None)
            if kind in self._raised:
                self._raised.discard(kind)
                persistent_notification.async_dismiss(
                    self._hass, self._notification(kind)
                )
            return
        started = self._since.setdefault(kind, now)
        if now - started >= after:
            self._raise(kind, kind, settings, language, params)

    def _raise(
        self,
        key: str,
        kind: str,
        settings: AlertSettings,
        language: str,
        params: dict[str, Any],
    ) -> None:
        if key in self._raised:
            return
        self._raised.add(key)
        title = _text(language, f"{kind}.title")
        message = _text(language, f"{kind}.message", **params)
        self._hass.bus.async_fire(
            EVENT_ALERT,
            {
                "entry_id": self._entry_id,
                "name": self._name,
                "type": kind,
                "title": title,
                "message": message,
            },
        )
        if settings.notify:
            persistent_notification.async_create(
                self._hass,
                message,
                title=title,
                notification_id=self._notification(key),
            )

    def _notification(self, key: str) -> str:
        return f"{DOMAIN}_{self._entry_id}_{key}"

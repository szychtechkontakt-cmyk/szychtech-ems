"""Download of the RCE (market energy price) from the PSE open data API.

The only part of the integration that talks to the internet, and only when
the user switches "Use RCE prices" on. It asks for the prices of today and
tomorrow (tomorrow appears in the afternoon), at most once per half an hour,
and a failure never disturbs the rest of the EMS: the last good prices are
kept until they no longer cover the present moment, and the optimiser then
falls back to self-consumption.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any, Final

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .engine.prices import (
    RCE_API_BASE,
    PriceCurve,
    PriceDataError,
    parse_rce,
    rce_query_url,
)

_LOGGER = logging.getLogger(__name__)

REFRESH: Final = timedelta(minutes=30)
# With less than this left on the curve the next day's prices are due.
REFRESH_NEAR_END: Final = timedelta(minutes=10)
NEAR_END: Final = timedelta(hours=6)
RETRY: Final = timedelta(minutes=5)
REQUEST_TIMEOUT: Final = 15  # seconds, per request
MAX_PAGES: Final = 6
MAX_BYTES: Final = 2_000_000


def _declared_length(response: aiohttp.ClientResponse) -> int:
    """The size the server announced (0 when it did not say)."""
    try:
        return int(response.headers.get("Content-Length", 0) or 0)
    except ValueError:
        return 0


class RceFeed:
    """Holds the latest RCE curve and refreshes it politely."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self.curve: PriceCurve | None = None
        self.last_error: str | None = None
        self._next_attempt: datetime | None = None

    def clear(self) -> None:
        """Forget everything (the user switched the feed off)."""
        self.curve = None
        self.last_error = None
        self._next_attempt = None

    async def async_update(self, now: datetime, today: date) -> None:
        """Refresh the curve if it is due. Never raises."""
        if self._next_attempt is not None and now < self._next_attempt:
            return
        try:
            rows = await self._download(today, today + timedelta(days=1))
            curve = PriceCurve(parse_rce(rows), fetched_at=now)
        except (PriceDataError, TimeoutError, aiohttp.ClientError, ValueError) as err:
            self.last_error = str(err) or type(err).__name__
            self._next_attempt = now + RETRY
            _LOGGER.warning("Could not download the RCE prices: %s", self.last_error)
            return
        self.curve = curve
        self.last_error = None
        near_end = curve.end - now < NEAR_END
        self._next_attempt = now + (REFRESH_NEAR_END if near_end else REFRESH)

    async def _download(self, first: date, last: date) -> list[dict[str, Any]]:
        session = async_get_clientsession(self._hass)
        url = rce_query_url(first, last)
        rows: list[dict[str, Any]] = []
        for _page in range(MAX_PAGES):
            async with (
                asyncio.timeout(REQUEST_TIMEOUT),
                session.get(
                    url,
                    headers={"Accept": "application/json"},
                    allow_redirects=False,
                ) as response,
            ):
                response.raise_for_status()
                if _declared_length(response) > MAX_BYTES:
                    raise PriceDataError("the answer is unexpectedly large")
                payload = await response.json(content_type=None)
            if not isinstance(payload, dict) or not isinstance(
                payload.get("value"), list
            ):
                raise PriceDataError("unexpected answer from the price service")
            rows.extend(row for row in payload["value"] if isinstance(row, dict))
            next_link = payload.get("nextLink")
            if not next_link:
                return rows
            if not isinstance(next_link, str) or not next_link.startswith(RCE_API_BASE):
                raise PriceDataError("unexpected next page address")
            url = next_link
        raise PriceDataError("too many pages in the answer")

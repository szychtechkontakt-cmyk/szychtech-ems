"""Tests for the RCE market prices in Home Assistant (download, entities,
failure handling and the market strategy), against a mocked PSE service."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, CONF_NAME
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.szychtech_ems.const import (
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)
from custom_components.szychtech_ems.engine.prices import RCE_API_BASE

API = re.compile(r"https://api\.raporty\.pse\.pl/api/rce-pln")
USE_RCE = "switch.dom_use_rce_prices"
STATUS = "sensor.dom_rce_status"
PRICE = "sensor.dom_rce_market_price"
SELL = "sensor.dom_sale_price_now"
BUY = "sensor.dom_purchase_price_now"
STRATEGY = "select.dom_strategy"
RECOMMENDATION = "sensor.dom_recommendation"

# 20:00 in Warsaw (UTC+2 in June): the evening price peak.
EVENING = "2026-06-21 18:00:00+00:00"
# PLN/MWh by local hour: cheap at noon, a high peak in the evening.
PRICE_BY_HOUR = {
    **dict.fromkeys(range(0, 6), 400.0),
    **dict.fromkeys(range(6, 10), 700.0),
    **dict.fromkeys(range(10, 16), 150.0),
    **dict.fromkeys(range(16, 19), 600.0),
    **dict.fromkeys(range(19, 22), 2000.0),
    **dict.fromkeys(range(22, 24), 500.0),
}


def rce_rows() -> list[dict[str, Any]]:
    """Two business days (21 and 22 June) of quarter-hour rows, as PSE sends."""
    first = datetime(2026, 6, 20, 22, 0, tzinfo=UTC)  # 00:00 local on 21 June
    rows = []
    for index in range(2 * 96):
        start = first + index * timedelta(minutes=15)
        local_hour = (start + timedelta(hours=2)).hour
        rows.append(
            {
                "dtime_utc": (start + timedelta(minutes=15)).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "rce_pln": PRICE_BY_HOUR[local_hour],
                "business_date": (start + timedelta(hours=2)).strftime("%Y-%m-%d"),
            }
        )
    return rows


async def _setup(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    when: str = EVENING,
) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Warsaw")
    freezer.move_to(when)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"},
        options=dict(SIMULATION_DEFAULTS),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def _turn_on(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: USE_RCE}, blocking=True
    )
    await hass.async_block_till_done()


# --- off by default ----------------------------------------------------------


async def test_nothing_is_downloaded_unless_the_user_switches_it_on(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    await _setup(hass, freezer)

    assert _state(hass, USE_RCE).state == "off"
    assert _state(hass, STATUS).state == "disabled"
    assert _state(hass, PRICE).state == "unknown"
    assert aioclient_mock.call_count == 0  # no connection to the internet


# --- download and entities ---------------------------------------------------


async def test_switching_on_downloads_and_publishes_the_prices(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    await _setup(hass, freezer)
    await _turn_on(hass)

    assert aioclient_mock.call_count == 1
    url = str(aioclient_mock.mock_calls[0][1])
    assert "business_date" in url
    assert "2026-06-21" in url
    assert "2026-06-22" in url

    assert _state(hass, STATUS).state == "ok"
    assert float(_state(hass, PRICE).state) == pytest.approx(2000.0)
    assert float(_state(hass, SELL).state) == pytest.approx(2.0)  # PLN/MWh / 1000
    assert float(_state(hass, BUY).state) > 0  # the simulated tariff
    attributes = _state(hass, PRICE).attributes
    assert attributes["cheapest_hours"]
    assert attributes["priciest_hours"]
    assert attributes["hourly"][0]["pln_per_mwh"] == pytest.approx(2000.0)
    # Tomorrow's cheap midday hours carry the "+1" marker.
    assert any(hour.endswith("+1") for hour in attributes["cheapest_hours"])


async def test_prices_are_downloaded_at_most_every_half_hour(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    entry = await _setup(hass, freezer)
    await _turn_on(hass)
    assert aioclient_mock.call_count == 1

    freezer.tick(timedelta(minutes=10))
    await entry.runtime_data.async_refresh()
    assert aioclient_mock.call_count == 1  # still cached

    freezer.tick(timedelta(minutes=25))
    await entry.runtime_data.async_refresh()
    assert aioclient_mock.call_count == 2  # due again


async def test_switching_off_forgets_the_prices(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    await _setup(hass, freezer)
    await _turn_on(hass)
    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: USE_RCE}, blocking=True
    )
    await hass.async_block_till_done()

    assert _state(hass, STATUS).state == "disabled"
    assert _state(hass, PRICE).state == "unknown"


async def test_the_choice_survives_a_restart(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    mock_restore_cache(hass, [State(USE_RCE, "on")])
    await _setup(hass, freezer)

    assert _state(hass, USE_RCE).state == "on"
    assert _state(hass, STATUS).state == "ok"
    assert aioclient_mock.call_count == 1


# --- the service misbehaves --------------------------------------------------


async def test_a_failing_service_never_disturbs_the_ems(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, status=500)
    entry = await _setup(hass, freezer)
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: STRATEGY, "option": "market"},
        blocking=True,
    )
    await _turn_on(hass)

    assert _state(hass, STATUS).state == "error"
    assert _state(hass, STATUS).attributes["error"]
    assert _state(hass, PRICE).state == "unknown"
    # The EMS still works: it falls back to self-consumption and says so.
    assert _state(hass, "sensor.dom_status").state == "ok"
    explanations = _state(hass, RECOMMENDATION).attributes["all_recommendations"]
    assert any("market prices" in text for text in explanations)
    assert entry.runtime_data.last_update_success


async def test_a_failed_download_is_retried_after_five_minutes(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, status=503)
    entry = await _setup(hass, freezer)
    await _turn_on(hass)
    assert aioclient_mock.call_count == 1

    freezer.tick(timedelta(minutes=2))
    await entry.runtime_data.async_refresh()
    assert aioclient_mock.call_count == 1  # too soon, no hammering

    aioclient_mock.clear_requests()
    aioclient_mock.get(API, json={"value": rce_rows()})
    freezer.tick(timedelta(minutes=4))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1
    assert _state(hass, STATUS).state == "ok"


async def test_garbage_from_the_service_is_refused(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": [{"dtime_utc": "x", "rce_pln": "y"}]})
    await _setup(hass, freezer)
    await _turn_on(hass)
    assert _state(hass, STATUS).state == "error"
    assert _state(hass, PRICE).state == "unknown"


async def test_further_pages_are_followed(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    rows = rce_rows()
    page_two = re.compile(r"\$after=PAGE2")
    aioclient_mock.get(page_two, json={"value": rows[100:]})
    aioclient_mock.get(
        API, json={"value": rows[:100], "nextLink": f"{RCE_API_BASE}?$after=PAGE2"}
    )
    await _setup(hass, freezer)
    await _turn_on(hass)

    assert aioclient_mock.call_count == 2
    assert _state(hass, STATUS).state == "ok"
    assert float(_state(hass, PRICE).state) == pytest.approx(2000.0)


async def test_a_next_page_on_a_foreign_host_is_not_followed(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(
        API,
        json={"value": rce_rows()[:100], "nextLink": "https://evil.example/rce"},
    )
    await _setup(hass, freezer)
    await _turn_on(hass)

    assert aioclient_mock.call_count == 1  # never contacted the other host
    assert _state(hass, STATUS).state == "error"


async def test_prices_that_do_not_cover_now_are_marked_out_of_date(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    entry = await _setup(hass, freezer)
    await _turn_on(hass)
    assert _state(hass, STATUS).state == "ok"

    # Three days later, with the service down: nothing covers the moment.
    aioclient_mock.clear_requests()
    aioclient_mock.get(API, status=500)
    freezer.tick(timedelta(days=3))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, STATUS).state == "stale"
    assert _state(hass, SELL).state == "unknown"


# --- the market strategy -----------------------------------------------------


async def test_the_market_strategy_sells_from_the_battery_at_the_evening_peak(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    await _setup(hass, freezer)
    await _turn_on(hass)
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: STRATEGY, "option": "market"},
        blocking=True,
    )
    await hass.async_block_till_done()

    recommendation = _state(hass, RECOMMENDATION)
    assert recommendation.state == "sell_from_battery_peak"
    assert "Selling" in recommendation.attributes["explanation"]
    assert recommendation.attributes["battery_setpoint_w"] < 0
    # Still only a recommendation: monitoring mode sends nothing.
    assert recommendation.attributes["executed"] is False


async def test_without_the_market_strategy_the_prices_do_not_change_the_plan(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    await _setup(hass, freezer)
    await _turn_on(hass)

    assert _state(hass, STRATEGY).state == "self_consumption"
    assert _state(hass, RECOMMENDATION).state != "sell_from_battery_peak"

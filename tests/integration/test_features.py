"""Tests of the later features in Home Assistant: PV forecast, tariff zones,
energy counted from power sensors, alerts and the recommendation log."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.logbook.const import (
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.const import ATTR_ENTITY_ID, ATTR_UNIT_OF_MEASUREMENT, CONF_NAME
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    mock_restore_cache,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.szychtech_ems import logbook
from custom_components.szychtech_ems.alerts import (
    EVENT_ALERT,
    EVENT_RECOMMENDATION,
    AlertCenter,
    AlertSettings,
)
from custom_components.szychtech_ems.const import (
    CONF_BATTERY_SOC_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_LOAD_POWER_ENTITY,
    CONF_PV_FORECAST_REMAINING_ENTITY,
    CONF_PV_FORECAST_TOMORROW_ENTITY,
    CONF_PV_POWER_ENTITY,
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)
from custom_components.szychtech_ems.engine.models import Quantity
from custom_components.szychtech_ems.installation import INSTALLATION_DEFAULTS

from .test_rce import API, USE_RCE, rce_rows

NOON = "2026-06-21 12:30:00+00:00"  # 14:30 in Warsaw
PV = "sensor.inverter_pv_power"
LOAD = "sensor.house_power"
GRID = "sensor.meter_grid_power"
SOC = "sensor.battery_soc"
FORECAST_LEFT = "sensor.forecast_left"
FORECAST_TOMORROW = "sensor.forecast_tomorrow"


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def _sim(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: str = NOON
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


async def _entities(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    extra: dict[str, Any] | None = None,
) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Warsaw")
    freezer.move_to(NOON)
    hass.states.async_set(PV, "3000", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set(LOAD, "1000", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set(GRID, "-2000", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set(SOC, "60", {ATTR_UNIT_OF_MEASUREMENT: "%"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"},
        options={
            CONF_PV_POWER_ENTITY: PV,
            CONF_LOAD_POWER_ENTITY: LOAD,
            CONF_GRID_POWER_ENTITY: GRID,
            CONF_BATTERY_SOC_ENTITY: SOC,
            **INSTALLATION_DEFAULTS,
            **(extra or {}),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


# --- PV forecast ---------------------------------------------------------------------


async def test_the_simulation_provides_a_pv_forecast(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _sim(hass, freezer)
    left = _state(hass, "sensor.dom_pv_forecast_rest_of_today")
    tomorrow = _state(hass, "sensor.dom_pv_forecast_tomorrow")
    assert left.attributes["source"] == "simulation"
    assert 0 < float(left.state) < float(tomorrow.state)
    assert 20 < float(tomorrow.state) < 90  # a 6 kW array, a clear summer day


async def test_forecast_sensors_of_the_user_are_read_and_converted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(FORECAST_LEFT, "7500", {ATTR_UNIT_OF_MEASUREMENT: "Wh"})
    hass.states.async_set(FORECAST_TOMORROW, "31.5", {ATTR_UNIT_OF_MEASUREMENT: "kWh"})
    await _entities(
        hass,
        freezer,
        {
            CONF_PV_FORECAST_REMAINING_ENTITY: FORECAST_LEFT,
            CONF_PV_FORECAST_TOMORROW_ENTITY: FORECAST_TOMORROW,
        },
    )
    assert float(_state(hass, "sensor.dom_pv_forecast_rest_of_today").state) == (
        pytest.approx(7.5)
    )
    assert float(_state(hass, "sensor.dom_pv_forecast_tomorrow").state) == (
        pytest.approx(31.5)
    )


async def test_an_unusable_forecast_sensor_gives_no_forecast(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(FORECAST_LEFT, "unavailable", {})
    hass.states.async_set(FORECAST_TOMORROW, "-5", {ATTR_UNIT_OF_MEASUREMENT: "kWh"})
    await _entities(
        hass,
        freezer,
        {
            CONF_PV_FORECAST_REMAINING_ENTITY: FORECAST_LEFT,
            CONF_PV_FORECAST_TOMORROW_ENTITY: FORECAST_TOMORROW,
        },
    )
    assert _state(hass, "sensor.dom_pv_forecast_rest_of_today").state == "unknown"
    assert _state(hass, "sensor.dom_pv_forecast_tomorrow").state == "unknown"


async def test_without_forecast_sensors_there_are_no_forecast_entities(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _entities(hass, freezer)
    assert hass.states.get("sensor.dom_pv_forecast_tomorrow") is None


# --- tariff zones and costs ----------------------------------------------------------


async def test_the_tariff_zone_sets_the_import_price(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _sim(hass, freezer)  # 14:30 local: inside the cheap 13-15
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: "select.dom_tariff", "option": "two_zone"},
        blocking=True,
    )
    await hass.async_block_till_done()
    price = entry.runtime_data.data.snapshot.get(Quantity.IMPORT_PRICE)
    assert price is not None
    assert price.value == pytest.approx(0.45)  # the cheap zone default

    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: "number.dom_cheap_zone_price", "value": 0.4},
        blocking=True,
    )
    # The debounced request may still be waiting; ask for the update directly.
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    price = entry.runtime_data.data.snapshot.get(Quantity.IMPORT_PRICE)
    assert price is not None
    assert price.value == pytest.approx(0.4)


async def test_zone_prices_become_the_cost_thresholds(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _sim(hass, freezer)
    coordinator = entry.runtime_data
    assert coordinator._effective_preferences(None).expensive_price == 1.2
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: "select.dom_tariff", "option": "two_zone"},
        blocking=True,
    )
    effective = coordinator._effective_preferences(None)
    assert (effective.cheap_price, effective.expensive_price) == (0.45, 0.95)
    assert coordinator.preferences.expensive_price == 1.2  # the user's stays


async def test_cheap_zone_hours_are_validated(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _sim(hass, freezer)
    await hass.services.async_call(
        "text",
        "set_value",
        {ATTR_ENTITY_ID: "text.dom_cheap_zone_hours", "value": "0-6, 22-24"},
        blocking=True,
    )
    assert entry.runtime_data.price_model.zone_cheap_hours == "0-6, 22-24"
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "text",
            "set_value",
            {ATTR_ENTITY_ID: "text.dom_cheap_zone_hours", "value": "5-5"},
            blocking=True,
        )
    assert entry.runtime_data.price_model.zone_cheap_hours == "0-6, 22-24"


async def test_cost_and_alert_settings_are_adjustable(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _sim(hass, freezer)
    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: "number.dom_battery_wear_cost", "value": 0.3},
        blocking=True,
    )
    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: "number.dom_price_alert_threshold", "value": 2.5},
        blocking=True,
    )
    assert entry.runtime_data.price_model.cycle_cost_per_kwh == pytest.approx(0.3)
    assert entry.runtime_data.alert_settings.price_per_kwh == pytest.approx(2.5)


async def test_the_ev_switch_sets_the_preference(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _sim(hass, freezer)
    switch = "switch.dom_charge_the_car_only_when_cheap"
    assert _state(hass, switch).state == "off"
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: switch}, blocking=True
    )
    assert entry.runtime_data.preferences.ev_cheap_only is True


# --- energy counted from power sensors -----------------------------------------------


async def test_energy_is_counted_from_power_sensors(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _entities(hass, freezer)
    coordinator = entry.runtime_data
    for _ in range(6):  # 30 minutes of 3 kW production
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(PV, "3000", {ATTR_UNIT_OF_MEASUREMENT: "W"})
        hass.states.async_set(GRID, "-2000", {ATTR_UNIT_OF_MEASUREMENT: "W"})
        await coordinator.async_refresh()
    await hass.async_block_till_done()

    pv = _state(hass, "sensor.dom_pv_energy")
    assert pv.attributes["device_class"] == "energy"
    assert pv.attributes["state_class"] == "total_increasing"
    assert float(pv.state) == pytest.approx(1.5, abs=0.3)  # 3 kW for 0.5 h
    assert float(_state(hass, "sensor.dom_energy_sold_to_the_grid").state) == (
        pytest.approx(1.0, abs=0.2)
    )
    assert float(_state(hass, "sensor.dom_energy_bought_from_the_grid").state) == 0.0


async def test_counted_energy_survives_a_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    mock_restore_cache(hass, [State("sensor.dom_pv_energy", "12.5")])
    await _entities(hass, freezer)
    assert float(_state(hass, "sensor.dom_pv_energy").state) >= 12.5


async def test_the_simulation_does_not_double_count_energy(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _sim(hass, freezer)
    # The simulation has its own totals on its own device.
    assert hass.states.get("sensor.dom_simulation_pv_energy") is not None


# --- alerts and the recommendation log ----------------------------------------------


async def test_tomorrows_price_peak_raises_an_alert_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    events = async_capture_events(hass, EVENT_ALERT)
    entry = await _sim(hass, freezer, "2026-06-21 18:00:00+00:00")
    with patch(
        "custom_components.szychtech_ems.alerts.persistent_notification.async_create"
    ) as create:
        await hass.services.async_call(
            "switch", "turn_on", {ATTR_ENTITY_ID: USE_RCE}, blocking=True
        )
        await hass.async_block_till_done()
        await entry.runtime_data.async_refresh()  # a second update: no new alert
        await hass.async_block_till_done()

    peaks = [e for e in events if e.data["type"] == "price_peak_tomorrow"]
    assert len(peaks) == 1
    assert "2.00" in peaks[0].data["message"]
    assert create.call_count == 1


async def test_notifications_can_be_switched_off_but_events_still_fire(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.get(API, json={"value": rce_rows()})
    events = async_capture_events(hass, EVENT_ALERT)
    await _sim(hass, freezer, "2026-06-21 18:00:00+00:00")
    await hass.services.async_call(
        "switch",
        "turn_off",
        {ATTR_ENTITY_ID: "switch.dom_notifications"},
        blocking=True,
    )
    with patch(
        "custom_components.szychtech_ems.alerts.persistent_notification.async_create"
    ) as create:
        await hass.services.async_call(
            "switch", "turn_on", {ATTR_ENTITY_ID: USE_RCE}, blocking=True
        )
        await hass.async_block_till_done()
    assert events  # automations still get the event
    assert create.call_count == 0


async def test_a_long_failure_and_a_silent_sensor_raise_alerts_and_clear(
    hass: HomeAssistant,
) -> None:
    center = AlertCenter(hass, "abc", "Dom")
    events = async_capture_events(hass, EVENT_ALERT)
    settings = AlertSettings()
    start = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)

    def data(error: bool, issues: dict[str, str]) -> Any:
        prices = SimpleNamespace(
            state="error" if error else "ok",
            error="timeout",
            tomorrow_peak_sell=None,
            tomorrow_peak_hour=None,
        )
        return SimpleNamespace(
            prices=prices, data_issues=issues, plan=None, commissioning=None
        )

    with (
        patch(
            "custom_components.szychtech_ems.alerts.persistent_notification.async_create"
        ) as create,
        patch(
            "custom_components.szychtech_ems.alerts.persistent_notification.async_dismiss"
        ) as dismiss,
    ):
        broken = data(True, {"pv_power": "unavailable"})
        center.process(broken, settings, start, "en")
        center.process(broken, settings, start + timedelta(minutes=9), "en")
        assert events == []  # too soon for either
        center.process(broken, settings, start + timedelta(minutes=11), "en")
        await hass.async_block_till_done()
        assert [e.data["type"] for e in events] == ["data_problem"]
        center.process(broken, settings, start + timedelta(minutes=70), "en")
        await hass.async_block_till_done()
        assert sorted(e.data["type"] for e in events) == ["data_problem", "rce_error"]
        center.process(broken, settings, start + timedelta(minutes=80), "en")
        await hass.async_block_till_done()
        assert len(events) == 2  # raised once only
        assert create.call_count == 2

        center.process(data(False, {}), settings, start + timedelta(minutes=90), "en")
        assert dismiss.call_count == 2  # both causes are gone


async def test_a_changed_recommendation_is_logged_as_an_event(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    events = async_capture_events(hass, EVENT_RECOMMENDATION)
    await _sim(hass, freezer)  # noon: charging from the PV surplus
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: "select.dom_strategy", "option": "reserve"},
        blocking=True,
    )
    freezer.move_to("2026-06-21 23:30:00+00:00")  # night: discharging
    await hass.config_entries.async_entries(DOMAIN)[0].runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert events, "no recommendation event"
    event = events[-1]
    assert event.data["name"] == "Dom"
    assert event.data["reason"]
    assert event.data["explanation"]


async def test_the_logbook_describes_both_events(hass: HomeAssistant) -> None:
    described: dict[str, Any] = {}

    def register(domain: str, event_type: str, describe: Any) -> None:
        assert domain == DOMAIN
        described[event_type] = describe

    logbook.async_describe_events(hass, register)
    assert set(described) == {EVENT_RECOMMENDATION, EVENT_ALERT}

    recommendation = described[EVENT_RECOMMENDATION](
        Event(EVENT_RECOMMENDATION, {"name": "Dom", "explanation": "Charging."})
    )
    assert recommendation[LOGBOOK_ENTRY_NAME] == "Dom"
    assert recommendation[LOGBOOK_ENTRY_MESSAGE] == "Charging."
    alert = described[EVENT_ALERT](
        Event(EVENT_ALERT, {"title": "Peak", "message": "Tomorrow."})
    )
    assert alert[LOGBOOK_ENTRY_NAME] == "Peak"
    assert alert[LOGBOOK_ENTRY_MESSAGE] == "Tomorrow."

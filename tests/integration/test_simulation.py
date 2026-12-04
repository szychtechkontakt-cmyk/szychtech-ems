"""Tests for the simulated installation in Home Assistant."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.szychtech_ems.const import (
    CONF_BATTERY_CAPACITY_KWH,
    CONF_EV_CHARGER_KW,
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)

PREFIX = "sensor.dom_simulation_"


async def _setup(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    when: str,
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(when)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "simulation"},
        options=options if options is not None else dict(SIMULATION_DEFAULTS),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _value(hass: HomeAssistant, entity_id: str) -> float:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return float(state.state)


async def test_noon_produces_pv_and_is_marked_simulated(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 13:00:00+00:00")

    state = hass.states.get(f"{PREFIX}pv_power")
    assert state is not None
    assert float(state.state) > 5000  # close to the 6 kW peak
    assert state.attributes["simulated"] is True
    assert state.attributes["unit_of_measurement"] == "W"

    assert _value(hass, f"{PREFIX}battery_charge") == 50
    status = hass.states.get(f"{PREFIX}simulation_status")
    assert status is not None
    assert status.state == "running"


async def test_night_has_no_pv(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 02:00:00+00:00")
    assert _value(hass, f"{PREFIX}pv_power") == 0
    assert _value(hass, f"{PREFIX}house_consumption") > 0


async def test_energy_accumulates_over_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 12:00:00+00:00")
    assert _value(hass, f"{PREFIX}pv_energy") == 0

    for _ in range(4):
        freezer.tick(timedelta(minutes=15))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    pv_kwh = _value(hass, f"{PREFIX}pv_energy")
    assert 4.5 < pv_kwh < 6.5  # about one hour near the 6 kW peak
    assert _value(hass, f"{PREFIX}battery_charge") > 50
    # At noon the battery stores PV instead of selling it, so the "savings"
    # of this hour alone are negative; they pay off in the evening.
    assert _value(hass, f"{PREFIX}pv_energy_used_on_site") > 0


async def test_battery_saves_money_over_a_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, freezer, "2026-06-21 00:00:00+00:00")
    for _ in range(24):
        freezer.tick(timedelta(hours=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert _value(hass, f"{PREFIX}savings") > 0


async def test_simulation_device(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
) -> None:
    entry = await _setup(hass, freezer, "2026-06-21 12:00:00+00:00")
    sim_id = (DOMAIN, f"{entry.entry_id}_simulation")
    devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    sim = [d for d in devices if sim_id in d.identifiers]
    assert len(sim) == 1
    assert sim[0].name == "Dom simulation"
    assert sim[0].model == "Simulator"


async def test_optional_devices_are_omitted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    options = {
        **SIMULATION_DEFAULTS,
        CONF_BATTERY_CAPACITY_KWH: 0,
        CONF_EV_CHARGER_KW: 0,
    }
    await _setup(hass, freezer, "2026-06-21 12:00:00+00:00", options)

    assert hass.states.get(f"{PREFIX}pv_power") is not None
    for missing in ("battery_power", "battery_charge", "ev_charging_power"):
        assert hass.states.get(f"{PREFIX}{missing}") is None, missing


async def test_entities_mode_has_no_simulated_sensors(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    simulated = [
        s.entity_id
        for s in hass.states.async_all("sensor")
        if s.attributes.get("simulated")
    ]
    assert simulated == []

"""Tests for the Home Assistant entities data source (real sensors)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, CONF_NAME
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.szychtech_ems.const import (
    CONF_BATTERY_CAPACITY_KWH,
    CONF_BATTERY_SOC_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_INVERT_BATTERY_SIGN,
    CONF_INVERT_GRID_SIGN,
    CONF_LOAD_POWER_ENTITY,
    CONF_PV_POWER_ENTITY,
    CONF_SOURCE_MODE,
    DOMAIN,
)
from custom_components.szychtech_ems.engine.models import Quantity
from custom_components.szychtech_ems.installation import INSTALLATION_DEFAULTS

PV = "sensor.inverter_pv_power"
LOAD = "sensor.house_power"
GRID = "sensor.meter_grid_power"
SOC = "sensor.battery_soc"

ENTITIES: dict[str, Any] = {
    CONF_PV_POWER_ENTITY: PV,
    CONF_LOAD_POWER_ENTITY: LOAD,
    CONF_GRID_POWER_ENTITY: GRID,
    CONF_BATTERY_SOC_ENTITY: SOC,
    CONF_INVERT_GRID_SIGN: True,
    CONF_INVERT_BATTERY_SIGN: False,
}


def _set_states(
    hass: HomeAssistant, pv: str = "4.2", load: str = "1300", soc: str = "65"
) -> None:
    hass.states.async_set(PV, pv, {ATTR_UNIT_OF_MEASUREMENT: "kW"})
    hass.states.async_set(LOAD, load, {ATTR_UNIT_OF_MEASUREMENT: "W"})
    # This meter reports export as positive, hence invert_grid_sign.
    hass.states.async_set(GRID, "2900", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set(SOC, soc, {ATTR_UNIT_OF_MEASUREMENT: "%"})


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"},
        options={**ENTITIES, **INSTALLATION_DEFAULTS},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def test_config_flow_for_entities(hass: HomeAssistant) -> None:
    _set_states(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "entities"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTITIES)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "installation"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(INSTALLATION_DEFAULTS)
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_PV_POWER_ENTITY] == PV
    assert result["options"][CONF_BATTERY_CAPACITY_KWH] == 10.0


async def test_same_sensor_twice_is_rejected(hass: HomeAssistant) -> None:
    _set_states(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTITIES, CONF_LOAD_POWER_ENTITY: PV}
    )
    assert result["errors"] == {"base": "duplicate_entity"}


async def test_soc_sensor_requires_battery_capacity(hass: HomeAssistant) -> None:
    _set_states(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTITIES)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**INSTALLATION_DEFAULTS, CONF_BATTERY_CAPACITY_KWH: 0}
    )
    assert result["errors"] == {"base": "battery_capacity_required"}


async def test_real_sensors_drive_recommendations(hass: HomeAssistant) -> None:
    _set_states(hass)
    entry = await _setup(hass)

    assert _state(hass, "sensor.dom_status").state == "ok"
    assert _state(hass, "sensor.dom_status").attributes["data_issues"] == {}
    rec = _state(hass, "sensor.dom_recommendation")
    assert rec.state == "charge_from_pv_surplus"
    assert rec.attributes["based_on_simulation"] is False
    # 4.2 kW PV - 1300 W house = 2900 W surplus (kW converted to W).
    assert float(_state(hass, "sensor.dom_recommended_battery_power").state) == 2900

    snapshot = entry.runtime_data.data.snapshot
    assert snapshot is not None
    reading = snapshot.get(Quantity.GRID_POWER)
    assert reading is not None
    assert reading.value == -2900  # export, after inverting the vendor sign
    assert reading.source == GRID


async def test_unavailable_sensor_degrades_and_stops_commands(
    hass: HomeAssistant,
) -> None:
    _set_states(hass)
    await _setup(hass)

    hass.states.async_set(LOAD, "unavailable")
    await hass.config_entries.async_entries(DOMAIN)[0].runtime_data.async_refresh()
    await hass.async_block_till_done()

    status = _state(hass, "sensor.dom_status")
    assert status.state == "degraded"
    assert status.attributes["data_issues"] == {"load_power": "unavailable"}
    assert _state(hass, "sensor.dom_recommendation").state == "insufficient_data"
    assert _state(hass, "sensor.dom_safety_check").state == "no_command"


async def test_wrong_unit_is_reported(hass: HomeAssistant) -> None:
    _set_states(hass)
    await _setup(hass)

    hass.states.async_set(PV, "4.2", {ATTR_UNIT_OF_MEASUREMENT: "kWh"})
    await hass.config_entries.async_entries(DOMAIN)[0].runtime_data.async_refresh()
    await hass.async_block_till_done()

    issues = _state(hass, "sensor.dom_status").attributes["data_issues"]
    assert issues == {"pv_power": "bad_unit"}


async def test_out_of_date_sensors_stop_commands(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _set_states(hass)
    await _setup(hass)
    assert _state(hass, "sensor.dom_recommendation").state == "charge_from_pv_surplus"

    # The sensors stop reporting for 6 minutes (limit: 5 minutes).
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert _state(hass, "sensor.dom_recommendation").state == "insufficient_data"


async def test_options_flow_changes_entities(hass: HomeAssistant) -> None:
    _set_states(hass)
    entry = await _setup(hass)
    hass.states.async_set("sensor.other_pv", "1000", {ATTR_UNIT_OF_MEASUREMENT: "W"})

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "entities"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**ENTITIES, CONF_PV_POWER_ENTITY: "sensor.other_pv"}
    )
    assert result["step_id"] == "installation"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], dict(INSTALLATION_DEFAULTS)
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PV_POWER_ENTITY] == "sensor.other_pv"
    # 1000 W PV - 1300 W house: now a deficit, so the battery discharges.
    assert _state(hass, "sensor.dom_recommendation").state == "discharge_to_cover_load"


async def _observe(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, steps: int
) -> None:
    """Let the installation check watch the sensors for ``steps`` updates."""
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    for _ in range(steps):
        freezer.tick(timedelta(seconds=30))
        _set_states(hass)  # fresh reports, as live sensors give
        await coordinator.async_refresh()
        await hass.async_block_till_done()


async def test_installation_check_starts_collecting(hass: HomeAssistant) -> None:
    _set_states(hass)
    await _setup(hass)
    check = _state(hass, "sensor.dom_installation_check")
    assert check.state == "collecting"
    assert check.attributes["findings"] != []  # missing sensors are listed


async def test_installation_check_is_ok_for_consistent_sensors(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _set_states(hass)
    await _setup(hass)
    await _observe(hass, freezer, 25)
    check = _state(hass, "sensor.dom_installation_check")
    assert check.state == "ok"
    assert check.attributes["samples"] >= 20
    assert {f["code"] for f in check.attributes["findings"]} <= {"missing_sensor"}


async def test_installation_check_finds_a_wrong_grid_sign(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The vendor sign is not inverted although this meter needs it."""
    _set_states(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Dom",
        data={CONF_NAME: "Dom", CONF_SOURCE_MODE: "ha_entities"},
        options={**ENTITIES, **INSTALLATION_DEFAULTS, CONF_INVERT_GRID_SIGN: False},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await _observe(hass, freezer, 25)
    check = _state(hass, "sensor.dom_installation_check")
    assert check.state == "problem"
    codes = {f["code"] for f in check.attributes["findings"]}
    assert "flip_grid" in codes
    finding = next(f for f in check.attributes["findings"] if f["code"] == "flip_grid")
    assert "oddawanie" in finding["explanation"] or "export" in finding["explanation"]

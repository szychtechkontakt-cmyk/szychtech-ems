"""Tests for the control side in Home Assistant: modes, manual stop, safe start
and the simulated control that steers only the virtual installation."""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, CONF_NAME
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    mock_restore_cache,
)

from custom_components.szychtech_ems.const import (
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)
from custom_components.szychtech_ems.engine.adapters import CommandKind
from custom_components.szychtech_ems.engine.control import ControlMode
from custom_components.szychtech_ems.engine.optimizer import Strategy
from custom_components.szychtech_ems.engine.reasons import ReasonCode

MODE = "select.dom_control_mode"
STOP = "switch.dom_stop_ems"
STATE = "sensor.dom_control_state"
OPERATING = "sensor.dom_operating_mode"
NIGHT = "2026-06-21 02:00:00+00:00"


async def _setup(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: str = NIGHT
) -> MockConfigEntry:
    await hass.config.async_set_time_zone("UTC")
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


async def _call(hass: HomeAssistant, domain: str, service: str, **data: str) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)
    await hass.async_block_till_done()


async def _select_mode(hass: HomeAssistant, option: str) -> None:
    await _call(
        hass, "select", "select_option", **{ATTR_ENTITY_ID: MODE, "option": option}
    )


# --- safe defaults -------------------------------------------------------------------


async def test_starts_in_monitoring_and_nothing_can_reach_hardware(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    gate = entry.runtime_data.gate

    assert _state(hass, MODE).state == "monitoring"
    assert _state(hass, OPERATING).state == "monitoring"
    assert _state(hass, STATE).state == "monitoring"
    assert _state(hass, STOP).state == "off"
    assert not gate.armed
    assert not gate.has_real_adapter
    attributes = _state(hass, STATE).attributes
    assert attributes["real_hardware_reachable"] is False
    assert attributes["armed"] is False
    assert all(c["sent"] is False for c in attributes["commands"])


async def test_real_control_cannot_be_selected(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    assert "real_control" not in _state(hass, MODE).attributes["options"]
    with pytest.raises(HomeAssistantError):
        await _select_mode(hass, "real_control")
    with pytest.raises(ValueError, match="real control"):
        entry.runtime_data.set_control_mode(ControlMode.REAL_CONTROL)
    assert _state(hass, MODE).state == "monitoring"


# --- modes ---------------------------------------------------------------------------


async def test_recommendation_mode_sends_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    await _select_mode(hass, "recommendation")

    assert _state(hass, STATE).state == "recommending"
    assert _state(hass, OPERATING).state == "recommendation"
    assert entry.runtime_data.gate.simulated.history == []


async def test_simulated_control_steers_only_the_virtual_installation(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    coordinator = entry.runtime_data
    await _select_mode(hass, "simulated_control")

    assert _state(hass, STATE).state == "simulating"
    assert _state(hass, OPERATING).state == "simulated_control"
    points = coordinator.gate.simulated.set_points
    assert CommandKind.BATTERY_POWER in points
    assert points[CommandKind.BATTERY_POWER] < 0  # night: discharging
    assert coordinator.simulator is not None
    assert coordinator.simulator.battery_setpoint_w == points[CommandKind.BATTERY_POWER]
    commands = _state(hass, STATE).attributes["commands"]
    assert any(c["sent"] for c in commands)
    assert _state(hass, STATE).attributes["real_hardware_reachable"] is False


async def test_leaving_simulated_control_releases_the_simulation(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    coordinator = entry.runtime_data
    await _select_mode(hass, "simulated_control")
    await _select_mode(hass, "monitoring")

    assert coordinator.gate.simulated.set_points == {}
    assert coordinator.simulator is not None
    assert coordinator.simulator.battery_setpoint_w is None
    assert _state(hass, STATE).state == "monitoring"


async def test_unloading_hands_the_simulated_device_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    coordinator = entry.runtime_data
    await _select_mode(hass, "simulated_control")
    assert coordinator.gate.simulated.set_points

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert coordinator.gate.simulated.set_points == {}
    assert not coordinator.gate.armed


# --- manual stop ---------------------------------------------------------------------


async def test_manual_stop_blocks_control_and_hands_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass, freezer)
    coordinator = entry.runtime_data
    await _select_mode(hass, "simulated_control")
    assert coordinator.gate.simulated.set_points

    await _call(hass, "switch", "turn_on", **{ATTR_ENTITY_ID: STOP})
    assert _state(hass, STOP).state == "on"
    assert _state(hass, STATE).state == "stopped"
    assert coordinator.gate.simulated.set_points == {}
    assert coordinator.simulator is not None
    assert coordinator.simulator.battery_setpoint_w is None

    await _call(hass, "switch", "turn_off", **{ATTR_ENTITY_ID: STOP})
    assert _state(hass, STOP).state == "off"
    assert _state(hass, STATE).state == "simulating"


# --- after a restart -----------------------------------------------------------------


async def test_stop_and_safe_modes_are_restored_after_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    mock_restore_cache(hass, [State(STOP, "on"), State(MODE, "simulated_control")])
    entry = await _setup(hass, freezer)
    gate = entry.runtime_data.gate

    assert _state(hass, STOP).state == "on"  # a stopped EMS stays stopped
    assert _state(hass, MODE).state == "simulated_control"
    assert _state(hass, STATE).state == "stopped"
    assert gate.simulated.history == []  # nothing was sent while stopped


async def test_real_control_is_never_restored(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    mock_restore_cache(hass, [State(MODE, "real_control")])
    entry = await _setup(hass, freezer)

    assert _state(hass, MODE).state == "monitoring"
    assert entry.runtime_data.gate.mode is ControlMode.MONITORING
    assert not entry.runtime_data.gate.armed


async def test_unknown_restored_values_fall_back_to_safe_defaults(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    mock_restore_cache(hass, [State(MODE, "garbage"), State(STOP, "unknown")])
    await _setup(hass, freezer)
    assert _state(hass, MODE).state == "monitoring"
    assert _state(hass, STOP).state == "off"


# --- battery reserve -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "kept"), [("simulated_control", True), ("monitoring", False)]
)
async def test_the_reserve_holds_only_under_simulated_control(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mode: str, kept: bool
) -> None:
    entry = await _setup(hass, freezer)
    coordinator = entry.runtime_data
    coordinator.preferences = dataclasses.replace(
        coordinator.preferences, strategy=Strategy.RESERVE, reserve_soc_pct=48.0
    )
    await _select_mode(hass, mode)
    await coordinator.async_refresh()
    assert coordinator.simulator is not None

    lowest = 100.0
    for _ in range(48):  # four night hours
        freezer.tick(timedelta(minutes=5))
        await coordinator.async_refresh()
        soc = coordinator.simulator.soc_pct
        assert soc is not None
        lowest = min(lowest, soc)

    # One update interval of discharge may overshoot by a little.
    assert (lowest >= 47.0) is kept, lowest


async def test_the_log_starts_with_the_restored_settings(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    events = async_capture_events(hass, "szychtech_ems_recommendation")
    mock_restore_cache(hass, [State("select.dom_strategy", "cost")])
    entry = await _setup(hass, freezer)

    plan = entry.runtime_data.data.plan
    assert plan is not None
    assert plan.strategy is Strategy.COST
    assert plan.primary is not None
    # At night the default strategy discharges and the cost strategy does not:
    # an event here would mean the default plan was logged first.
    assert plan.primary.reason is not ReasonCode.DISCHARGE_TO_COVER_LOAD
    assert events == []

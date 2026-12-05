"""The example dashboard must reference exactly the entities that exist."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.szychtech_ems import dashboard
from custom_components.szychtech_ems.const import (
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_EV_POWER_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_INVERT_GRID_SIGN,
    CONF_LOAD_POWER_ENTITY,
    CONF_PV_POWER_ENTITY,
    CONF_SOURCE_MODE,
    DOMAIN,
    SIMULATION_DEFAULTS,
)
from custom_components.szychtech_ems.installation import INSTALLATION_DEFAULTS

STRINGS = Path(dashboard.__file__).parent / "strings.json"
NAMES = dashboard.load_names(STRINGS)

REAL_OPTIONS: dict[str, Any] = {
    CONF_PV_POWER_ENTITY: "sensor.inverter_pv",
    CONF_LOAD_POWER_ENTITY: "sensor.house",
    CONF_GRID_POWER_ENTITY: "sensor.meter",
    CONF_BATTERY_POWER_ENTITY: "sensor.bat_power",
    CONF_BATTERY_SOC_ENTITY: "sensor.bat_soc",
    CONF_EV_POWER_ENTITY: "sensor.wallbox",
    CONF_INVERT_GRID_SIGN: True,
    **INSTALLATION_DEFAULTS,
}


def _set_real_states(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.inverter_pv", "4.2", {ATTR_UNIT_OF_MEASUREMENT: "kW"})
    hass.states.async_set("sensor.house", "1300", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set("sensor.meter", "2900", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set("sensor.bat_power", "-500", {ATTR_UNIT_OF_MEASUREMENT: "W"})
    hass.states.async_set("sensor.bat_soc", "65", {ATTR_UNIT_OF_MEASUREMENT: "%"})
    hass.states.async_set("sensor.wallbox", "0", {ATTR_UNIT_OF_MEASUREMENT: "W"})


async def _setup(
    hass: HomeAssistant,
    *,
    mode: str,
    options: dict[str, Any],
    name: str = "Dom",
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=name,
        data={CONF_NAME: name, CONF_SOURCE_MODE: mode},
        options=options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _missing(hass: HomeAssistant, entities: dict[str, str]) -> list[str]:
    return [eid for eid in entities.values() if hass.states.get(eid) is None]


@pytest.mark.parametrize(
    "options",
    [
        dict(SIMULATION_DEFAULTS),
        {**SIMULATION_DEFAULTS, "battery_capacity_kwh": 0, "ev_charger_kw": 0},
    ],
    ids=["full", "no_battery_no_ev"],
)
async def test_dashboard_matches_simulation_entities(
    hass: HomeAssistant, options: dict[str, Any]
) -> None:
    await _setup(hass, mode="simulation", options=options)
    entities = dashboard.entity_ids(
        "Dom", simulation=True, options=options, names=NAMES
    )
    assert _missing(hass, entities) == []

    result = dashboard.build_dashboard(entities, simulation=True, language="pl")
    referenced = dashboard.collect_entities(result)
    assert all(hass.states.get(e) is not None for e in referenced)


async def test_unlisted_simulation_sensors_do_not_exist(hass: HomeAssistant) -> None:
    """Without battery and EV the dashboard must not expect their sensors."""
    options = {**SIMULATION_DEFAULTS, "battery_capacity_kwh": 0, "ev_charger_kw": 0}
    await _setup(hass, mode="simulation", options=options)
    prefix = "sensor.dom_simulation_"
    for gone in ("battery_power", "battery_charge", "ev_charging_power"):
        assert hass.states.get(prefix + gone) is None


async def test_dashboard_matches_real_sensor_entities(hass: HomeAssistant) -> None:
    _set_real_states(hass)
    await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)
    entities = dashboard.entity_ids(
        "Dom", simulation=False, options=REAL_OPTIONS, names=NAMES
    )
    assert _missing(hass, entities) == []

    result = dashboard.build_dashboard(entities, simulation=False, language="en")
    assert all(
        hass.states.get(e) is not None for e in dashboard.collect_entities(result)
    )


async def test_unconfigured_real_sensors_get_no_flow_entities(
    hass: HomeAssistant,
) -> None:
    options = {
        CONF_PV_POWER_ENTITY: "sensor.inverter_pv",
        CONF_LOAD_POWER_ENTITY: "sensor.house",
        "battery_capacity_kwh": 0,
    }
    _set_real_states(hass)
    await _setup(hass, mode="ha_entities", options=options)
    entities = dashboard.entity_ids(
        "Dom", simulation=False, options=options, names=NAMES
    )
    assert _missing(hass, entities) == []
    for gone in ("grid_power", "grid_import", "battery_power", "battery_charge"):
        assert hass.states.get(f"sensor.dom_{gone}") is None


async def test_flow_sensors_normalise_units_and_signs(hass: HomeAssistant) -> None:
    _set_real_states(hass)
    await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)

    def value(entity: str) -> float:
        state = hass.states.get(entity)
        assert state is not None, entity
        return float(state.state)

    assert value("sensor.dom_pv_power") == 4200  # 4.2 kW -> W
    assert value("sensor.dom_house_consumption") == 1300
    # The meter reports export as positive (invert_grid_sign): -2900 W.
    assert value("sensor.dom_grid_power") == -2900
    assert value("sensor.dom_grid_import") == 0
    assert value("sensor.dom_grid_export") == 2900
    assert value("sensor.dom_battery_power") == -500
    # Positive charging / discharging powers for readable dashboard labels.
    assert value("sensor.dom_battery_charging_power") == 0
    assert value("sensor.dom_battery_discharging_power") == 500
    assert value("sensor.dom_battery_charge") == 65


async def test_flow_sensor_is_unknown_when_the_source_is_unavailable(
    hass: HomeAssistant,
) -> None:
    _set_real_states(hass)
    entry = await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)

    hass.states.async_set("sensor.inverter_pv", "unavailable")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get("sensor.dom_pv_power")
    assert state is not None
    assert state.state == "unknown"


async def test_flow_sensor_goes_unknown_when_data_is_out_of_date(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _set_real_states(hass)
    await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)
    assert hass.states.get("sensor.dom_pv_power").state == "4200.0"  # type: ignore[union-attr]

    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.dom_pv_power")
    assert state is not None
    assert state.state == "unknown"  # a dead sensor is never shown as current


def _flow_entity(
    hass: HomeAssistant, entry: MockConfigEntry, key: str = "flow_diagram"
) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "image", DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert entity_id is not None
    return entity_id


async def _picture(
    hass: HomeAssistant,
    client_factory: ClientSessionGenerator,
    entry: MockConfigEntry,
    key: str = "flow_diagram",
) -> str:
    """The flow diagram as the dashboard would load it."""
    state = hass.states.get(_flow_entity(hass, entry, key))
    assert state is not None
    client = await client_factory()
    response = await client.get(state.attributes["entity_picture"])
    assert response.status == 200
    assert "svg" in response.headers["Content-Type"]
    svg = await response.text()
    ET.fromstring(svg)  # well-formed
    return svg


@pytest.mark.parametrize(
    ("language", "title", "simulation_badge"),
    [("pl", "PRZEPŁYW ENERGII", "SYMULACJA"), ("en", "ENERGY FLOW", "SIMULATION")],
)
async def test_flow_diagram_is_served_with_live_simulated_values(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    language: str,
    title: str,
    simulation_badge: str,
) -> None:
    await hass.config.async_update(language=language)
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-06-21 13:00:00+00:00")
    entry = await _setup(hass, mode="simulation", options=dict(SIMULATION_DEFAULTS))
    # The picture is served by the http server, started with the integration.
    svg = await _picture(hass, hass_client_no_auth, entry)

    assert title in svg
    assert simulation_badge in svg
    assert "kW" in svg  # noon: PV produces several kW
    assert "<animateMotion" in svg  # energy flows, particles move
    assert "<script" not in svg


async def test_phone_diagram_is_a_tall_picture_with_the_same_values(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    await hass.config.async_update(language="pl")
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-06-21 13:00:00+00:00")  # noon sun: several kW of PV
    entry = await _setup(hass, mode="simulation", options=dict(SIMULATION_DEFAULTS))
    wide = await _picture(hass, hass_client_no_auth, entry)
    phone = await _picture(hass, hass_client_no_auth, entry, "flow_diagram_portrait")

    def size(svg: str) -> tuple[float, float]:
        root = ET.fromstring(svg)
        return float(root.get("width", "0")), float(root.get("height", "0"))

    width, height = size(phone)
    assert height > width  # portrait
    wide_w, wide_h = size(wide)
    assert wide_w > wide_h  # landscape
    assert "PRZEPŁYW ENERGII" in phone
    assert "kW" in phone


async def test_flow_diagram_follows_the_real_sensors(
    hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator
) -> None:
    await hass.config.async_update(language="pl")
    _set_real_states(hass)
    entry = await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)
    entity_id = _flow_entity(hass, entry)
    before = hass.states.get(entity_id)
    assert before is not None

    svg = await _picture(hass, hass_client_no_auth, entry)
    assert "4,20 kW" in svg  # 4.2 kW from the sensor
    assert "Oddawanie 2,90 kW" in svg  # meter reports export as positive
    assert "SYMULACJA" not in svg  # real data is never marked simulated

    hass.states.async_set("sensor.inverter_pv", "2", {ATTR_UNIT_OF_MEASUREMENT: "kW"})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    after = hass.states.get(entity_id)
    assert after is not None
    assert after.state != before.state  # new picture timestamp: dashboard reloads
    assert "2,00 kW" in await _picture(hass, hass_client_no_auth, entry)


async def test_flow_diagram_never_shows_a_dead_sensor(
    hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator
) -> None:
    await hass.config.async_update(language="pl")
    _set_real_states(hass)
    entry = await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)
    assert "FOTOWOLTAIKA" in await _picture(hass, hass_client_no_auth, entry)

    hass.states.async_set("sensor.inverter_pv", "unavailable")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    svg = await _picture(hass, hass_client_no_auth, entry)
    assert "FOTOWOLTAIKA" not in svg  # no stale value pretends to be current
    assert "NA ŻYWO" in svg


# --- export_dashboard service ---------------------------------------------

ENTITY_PATTERN = re.compile(r"\b(?:sensor|select|number)\.[a-z0-9_]+")


async def _export(hass: HomeAssistant, **data: str) -> Any:
    return await hass.services.async_call(
        DOMAIN,
        "export_dashboard",
        data,
        blocking=True,
        return_response=True,
    )


@pytest.mark.parametrize("language", ["en", "pl"])
async def test_export_service_references_only_existing_entities(
    hass: HomeAssistant, language: str
) -> None:
    """Right in any Home Assistant language: ids come from the registry."""
    await hass.config.async_update(language=language)
    await _setup(hass, mode="simulation", options=dict(SIMULATION_DEFAULTS))

    response = await _export(hass)

    wanted = set(ENTITY_PATTERN.findall(response["yaml"]))
    assert len(wanted) > 20
    assert [e for e in sorted(wanted) if hass.states.get(e) is None] == []
    assert response["installation"] == "Dom"
    assert response["language"] == language
    assert ("Przepływ energii" in response["yaml"]) == (language == "pl")


async def test_export_service_for_real_sensors(hass: HomeAssistant) -> None:
    _set_real_states(hass)
    await _setup(hass, mode="ha_entities", options=REAL_OPTIONS)

    response = await _export(hass, language="en")

    wanted = set(ENTITY_PATTERN.findall(response["yaml"]))
    assert [e for e in sorted(wanted) if hass.states.get(e) is None] == []
    assert "simulation" not in response["yaml"]
    assert "sensor.dom_pv_power" in wanted


async def test_export_service_needs_an_unambiguous_installation(
    hass: HomeAssistant,
) -> None:
    with pytest.raises(ServiceValidationError):
        await _export(hass)  # nothing set up

    first = await _setup(hass, mode="simulation", options=dict(SIMULATION_DEFAULTS))
    second = await _setup(
        hass, mode="simulation", options=dict(SIMULATION_DEFAULTS), name="Garaż"
    )
    with pytest.raises(ServiceValidationError):
        await _export(hass)  # two installations: must choose

    chosen = await _export(hass, config_entry=second.entry_id)
    assert chosen["installation"] == "Garaż"
    assert "sensor.garaz_recommendation" in chosen["yaml"]
    assert "sensor.dom_recommendation" not in chosen["yaml"]
    other = await _export(hass, config_entry=first.entry_id)
    assert other["installation"] == "Dom"


async def test_simulated_charging_and_discharging_powers_are_positive(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """At noon the battery charges; at night it discharges (both shown >= 0)."""
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-06-21 13:00:00+00:00")
    await _setup(hass, mode="simulation", options=dict(SIMULATION_DEFAULTS))
    prefix = "sensor.dom_simulation_battery_"

    def value(name: str) -> float:
        state = hass.states.get(prefix + name)
        assert state is not None, name
        return float(state.state)

    assert value("charging_power") > 0
    assert value("discharging_power") == 0
    assert value("charging_power") == value("power")

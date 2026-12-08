"""The consumption profile read from the real recorder statistics."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.szychtech_ems.planning import LoadHistory

SENSOR = "sensor.house_power"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Recorder, enable_custom_integrations: None
) -> None:
    """As in conftest, but the recorder has to be set up before ``hass``."""


async def test_profile_comes_from_the_statistics_in_watts(
    hass: HomeAssistant,
) -> None:
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    async_import_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC,
            has_sum=False,
            name=None,
            source="recorder",
            statistic_id=SENSOR,
            unit_class="power",
            unit_of_measurement="kW",
        ),
        [
            StatisticData(start=now - timedelta(hours=hours), mean=0.7)
            for hours in range(1, 8 * 24)
        ],
    )
    await async_wait_recording_done(hass)

    history = LoadHistory(hass, SENSOR)
    await history.async_update(dt_util.utcnow())

    assert history.profile is not None
    assert history.profile.days >= 7
    assert history.profile.power_w(dt_util.as_local(now)) == pytest.approx(700)


async def test_a_sensor_without_statistics_gives_no_values(
    hass: HomeAssistant,
) -> None:
    history = LoadHistory(hass, "sensor.unknown")
    await history.async_update(dt_util.utcnow())
    assert history.profile is not None
    assert history.profile.power_w(dt_util.now()) is None

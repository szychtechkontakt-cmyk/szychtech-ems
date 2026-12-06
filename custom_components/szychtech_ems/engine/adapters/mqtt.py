"""MQTT adapter skeleton.

Devices controlled over MQTT (ESPHome, OpenDTU/AhoyDTU, evcc, custom
controllers) each use their own topics and payload formats. An
``MqttProfile`` describes one device: the command topic of every set point,
plain or JSON payload, scale and sign. The publisher (Home Assistant's MQTT
client) is injected.

Set points are never published with the retain flag: a retained command
would be delivered again after a broker or device restart, long after the EMS
decided it, which is exactly the stale command the safety design forbids.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from .base import AdapterError, CommandKind, DeviceCommand


class PayloadFormat(StrEnum):
    PLAIN = "plain"  # the number as text, e.g. "-1500"
    JSON = "json"  # {"<json_key>": -1500}


class MqttPublisher(Protocol):
    """Publishes one message; provided by the integration."""

    async def publish(
        self, topic: str, payload: str, qos: int, retain: bool
    ) -> None: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class MqttSetPoint:
    """Command topic and encoding of one value."""

    topic: str
    payload_format: PayloadFormat = PayloadFormat.PLAIN
    json_key: str = "value"
    scale: float = 1.0  # published = physical / scale (e.g. 1000 for kW)
    invert_sign: bool = False
    decimals: int = 0
    min_value: float | None = None
    max_value: float | None = None

    def __post_init__(self) -> None:
        if not self.topic or any(c in self.topic for c in "#+"):
            raise ValueError("a command topic must be concrete (no wildcards)")
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("scale must be a positive number")
        if not 0 <= self.decimals <= 6:
            raise ValueError("decimals must be within 0..6")

    def payload(self, value: float) -> str:
        if not math.isfinite(value):
            raise AdapterError("value must be finite")
        if self.min_value is not None and value < self.min_value:
            raise AdapterError(f"{value} is below the device minimum {self.min_value}")
        if self.max_value is not None and value > self.max_value:
            raise AdapterError(f"{value} is above the device maximum {self.max_value}")
        number = (-value if self.invert_sign else value) / self.scale
        text = f"{number:.{self.decimals}f}"
        if self.payload_format is PayloadFormat.JSON:
            return json.dumps(
                {self.json_key: float(text) if self.decimals else int(text)}
            )
        return text


@dataclass(frozen=True, slots=True, kw_only=True)
class MqttProfile:
    """How to control one device over MQTT."""

    name: str
    battery_power: MqttSetPoint | None = None
    ev_limit: MqttSetPoint | None = None
    release_topic: str | None = None
    release_payload: str = "auto"
    qos: int = 1

    def __post_init__(self) -> None:
        if self.battery_power is None and self.ev_limit is None:
            raise ValueError("a profile must control at least one value")
        if self.qos not in (0, 1, 2):
            raise ValueError("qos must be 0, 1 or 2")
        if self.release_topic is not None and any(
            c in self.release_topic for c in "#+"
        ):
            raise ValueError("the release topic must be concrete (no wildcards)")

    def set_point_for(self, kind: CommandKind) -> MqttSetPoint | None:
        if kind is CommandKind.BATTERY_POWER:
            return self.battery_power
        return self.ev_limit


class MqttAdapter:
    """Publishes set points of one device through an MQTT publisher."""

    def __init__(self, profile: MqttProfile, publisher: MqttPublisher) -> None:
        self._profile = profile
        self._publisher = publisher

    @property
    def name(self) -> str:
        return f"mqtt:{self._profile.name}"

    @property
    def is_real_hardware(self) -> bool:
        return True

    def supports(self, kind: CommandKind) -> bool:
        return self._profile.set_point_for(kind) is not None

    async def _publish(self, topic: str, payload: str) -> None:
        try:
            await self._publisher.publish(topic, payload, self._profile.qos, False)
        except Exception as err:
            raise AdapterError(f"publish to {topic} failed: {err}") from err

    async def async_send(self, command: DeviceCommand) -> None:
        set_point = self._profile.set_point_for(command.kind)
        if set_point is None:
            raise AdapterError(f"{self.name} cannot set {command.kind}")
        await self._publish(set_point.topic, set_point.payload(command.value_w))

    async def async_release(self) -> None:
        if self._profile.release_topic is not None:
            await self._publish(
                self._profile.release_topic, self._profile.release_payload
            )

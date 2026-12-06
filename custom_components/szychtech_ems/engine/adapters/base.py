"""Common interface of device adapters."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable


class AdapterError(Exception):
    """A command could not be delivered (timeout, refused, bad answer)."""


class CommandKind(StrEnum):
    """What a command sets on a device."""

    BATTERY_POWER = "battery_power"  # W, + charge / - discharge
    EV_LIMIT = "ev_limit"  # W, maximum EV charging power (>= 0)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeviceCommand:
    """A validated set point for one device."""

    kind: CommandKind
    value_w: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.value_w):
            raise ValueError("value_w must be finite")
        if self.kind is CommandKind.EV_LIMIT and self.value_w < 0:
            raise ValueError("an EV limit cannot be negative")


@runtime_checkable
class DeviceAdapter(Protocol):
    """What the command gate needs from any device.

    ``release`` hands control back to the device's own logic (for example its
    built-in self-consumption mode). It is called on a manual stop, on
    repeated communication failures and when real control is disarmed, so the
    installation never stays on a stale set point.
    """

    @property
    def name(self) -> str: ...

    @property
    def is_real_hardware(self) -> bool: ...

    def supports(self, kind: CommandKind) -> bool: ...

    async def async_send(self, command: DeviceCommand) -> None:
        """Deliver ``command``; raise ``AdapterError`` if it was not accepted."""
        ...

    async def async_release(self) -> None:
        """Return control to the device; raise ``AdapterError`` on failure."""
        ...

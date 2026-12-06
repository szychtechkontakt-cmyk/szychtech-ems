"""Modbus TCP / RTU adapter skeleton.

The adapter is generic; a ``ModbusProfile`` describes one device model
(which registers, how they are scaled, how remote control is switched on and
how it is handed back). The transport (a Modbus TCP or RTU client) is
injected and is not part of the engine, so this module has no third-party
dependency and is fully testable with a fake transport.

There are deliberately no built-in profiles of real devices yet: a wrong
register on a real inverter is dangerous, so every profile must come from the
device's documentation and be tested on that device.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from .base import AdapterError, CommandKind, DeviceCommand
from .registers import Register, RegisterError, decode, encode


@dataclass(frozen=True, slots=True, kw_only=True)
class ModbusTcpSettings:
    host: str
    port: int = 502
    timeout_s: float = 3.0

    def __post_init__(self) -> None:
        if not self.host:
            raise ValueError("host is required")
        if not 0 < self.port <= 65535:
            raise ValueError("port must be within 1..65535")
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")


@dataclass(frozen=True, slots=True, kw_only=True)
class ModbusRtuSettings:
    port: str  # serial device, e.g. /dev/ttyUSB0 or COM3
    baudrate: int = 9600
    parity: str = "N"
    stopbits: int = 1
    bytesize: int = 8
    timeout_s: float = 3.0

    def __post_init__(self) -> None:
        if not self.port:
            raise ValueError("port is required")
        if self.parity not in ("N", "E", "O"):
            raise ValueError("parity must be N, E or O")
        if self.stopbits not in (1, 2) or self.bytesize not in (7, 8):
            raise ValueError("unsupported serial frame")
        if self.baudrate <= 0 or self.timeout_s <= 0:
            raise ValueError("baudrate and timeout_s must be positive")


class ModbusTransport(Protocol):
    """A connected Modbus client (TCP or RTU), provided by the integration."""

    async def write_registers(
        self, unit_id: int, address: int, values: Sequence[int]
    ) -> None: ...

    async def read_holding_registers(
        self, unit_id: int, address: int, count: int
    ) -> Sequence[int]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisterWrite:
    """A fixed value written to a register (for example a mode switch)."""

    register: Register
    value: float


@dataclass(frozen=True, slots=True, kw_only=True)
class ModbusProfile:
    """How to control one device model over Modbus.

    ``enable`` is written before a set point (for example "remote control
    mode on"), ``release`` hands control back to the device's own logic.
    With ``verify`` the written set point is read back and compared.
    """

    name: str
    unit_id: int = 1
    battery_power: Register | None = None
    ev_limit: Register | None = None
    enable: tuple[RegisterWrite, ...] = field(default_factory=tuple)
    release: tuple[RegisterWrite, ...] = field(default_factory=tuple)
    verify: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.unit_id <= 247:
            raise ValueError("unit_id must be within 0..247")
        if self.battery_power is None and self.ev_limit is None:
            raise ValueError("a profile must control at least one value")

    def register_for(self, kind: CommandKind) -> Register | None:
        if kind is CommandKind.BATTERY_POWER:
            return self.battery_power
        return self.ev_limit


class ModbusAdapter:
    """Drives one device through a Modbus transport and a profile."""

    def __init__(self, profile: ModbusProfile, transport: ModbusTransport) -> None:
        self._profile = profile
        self._transport = transport
        self._enabled = False

    @property
    def name(self) -> str:
        return f"modbus:{self._profile.name}"

    @property
    def is_real_hardware(self) -> bool:
        return True

    def supports(self, kind: CommandKind) -> bool:
        return self._profile.register_for(kind) is not None

    async def _write(self, register: Register, value: float) -> None:
        try:
            words = encode(register, value)
        except RegisterError as err:
            raise AdapterError(f"value refused before sending: {err}") from err
        try:
            await self._transport.write_registers(
                self._profile.unit_id, register.address, list(words)
            )
        except Exception as err:
            raise AdapterError(f"write to {register.address} failed: {err}") from err

    async def _verify(self, register: Register, value: float) -> None:
        try:
            words = await self._transport.read_holding_registers(
                self._profile.unit_id, register.address, register.data_type.words
            )
            read = decode(register, list(words))
        except Exception as err:
            raise AdapterError(
                f"read back of {register.address} failed: {err}"
            ) from err
        if abs(read - value) > register.scale:
            raise AdapterError(
                f"device reports {read} instead of {value} at {register.address}"
            )

    async def async_send(self, command: DeviceCommand) -> None:
        register = self._profile.register_for(command.kind)
        if register is None:
            raise AdapterError(f"{self.name} cannot set {command.kind}")
        if not self._enabled:
            for write in self._profile.enable:
                await self._write(write.register, write.value)
            self._enabled = True
        await self._write(register, command.value_w)
        if self._profile.verify:
            await self._verify(register, command.value_w)

    async def async_release(self) -> None:
        self._enabled = False
        for write in self._profile.release:
            await self._write(write.register, write.value)

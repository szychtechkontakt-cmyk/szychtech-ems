"""Simulated device: accepts commands and remembers them, touches nothing."""

from __future__ import annotations

from .base import AdapterError, CommandKind, DeviceCommand


class SimulatedAdapter:
    """Used by the simulated control mode and by tests.

    It records every command and the current set points, so the effect of
    control can be watched (and fed into the simulator) without hardware.
    ``fail_next`` makes the next calls fail, to exercise communication
    failure handling.
    """

    def __init__(self, name: str = "simulated") -> None:
        self._name = name
        self.set_points: dict[CommandKind, float] = {}
        self.history: list[DeviceCommand] = []
        self.releases = 0
        self.fail_next = 0

    @property
    def name(self) -> str:
        return self._name

    @property
    def is_real_hardware(self) -> bool:
        return False

    def supports(self, kind: CommandKind) -> bool:
        return True

    def _maybe_fail(self) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise AdapterError("simulated communication failure")

    async def async_send(self, command: DeviceCommand) -> None:
        self._maybe_fail()
        self.set_points[command.kind] = command.value_w
        self.history.append(command)

    async def async_release(self) -> None:
        self._maybe_fail()
        self.set_points.clear()
        self.releases += 1

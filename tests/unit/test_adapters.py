"""Tests for the device adapter skeletons (engine.adapters)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st

from engine.adapters import (
    AdapterError,
    CommandKind,
    DataType,
    DeviceAdapter,
    DeviceCommand,
    ModbusAdapter,
    ModbusProfile,
    ModbusRtuSettings,
    ModbusTcpSettings,
    MqttAdapter,
    MqttProfile,
    MqttSetPoint,
    PayloadFormat,
    Register,
    RegisterError,
    RegisterWrite,
    SimulatedAdapter,
    WordOrder,
    decode,
    encode,
)

BATTERY = DeviceCommand(kind=CommandKind.BATTERY_POWER, value_w=-1500)


# --- registers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("register", "value", "words"),
    [
        (Register(address=1), 1500, (1500,)),
        (Register(address=1), -1500, (0x10000 - 1500,)),
        (Register(address=1, scale=10), -1500, (0x10000 - 150,)),
        (Register(address=1, data_type=DataType.UINT16, scale=0.1), 1500, (15000,)),
        (Register(address=1, invert_sign=True), -1500, (1500,)),
        (Register(address=1, data_type=DataType.INT32), 70000, (1, 70000 - 65536)),
        (
            Register(address=1, data_type=DataType.INT32, word_order=WordOrder.LITTLE),
            70000,
            (70000 - 65536, 1),
        ),
        (Register(address=1, data_type=DataType.INT32), -1, (0xFFFF, 0xFFFF)),
    ],
)
def test_encode_handles_scale_sign_and_word_order(
    register: Register, value: float, words: tuple[int, ...]
) -> None:
    assert encode(register, value) == words
    assert decode(register, words) == pytest.approx(value)


@given(
    value=st.integers(min_value=-2_000_000, max_value=2_000_000),
    data_type=st.sampled_from(list(DataType)),
    order=st.sampled_from(list(WordOrder)),
    invert=st.booleans(),
)
def test_encode_decode_round_trip(
    value: int, data_type: DataType, order: WordOrder, invert: bool
) -> None:
    register = Register(
        address=10, data_type=data_type, word_order=order, invert_sign=invert
    )
    try:
        words = encode(register, value)
    except RegisterError:
        low, high = data_type.bounds
        assert not low <= (-value if invert else value) <= high
        return
    assert all(0 <= w <= 0xFFFF for w in words)
    assert decode(register, words) == value


def test_values_outside_the_device_range_are_refused() -> None:
    register = Register(address=1, min_value=-5000, max_value=5000)
    with pytest.raises(RegisterError, match="minimum"):
        encode(register, -6000)
    with pytest.raises(RegisterError, match="maximum"):
        encode(register, 6000)
    with pytest.raises(RegisterError, match="does not fit"):
        encode(Register(address=1, data_type=DataType.UINT16), -1)
    with pytest.raises(RegisterError):
        encode(register, float("nan"))


def test_bad_register_definitions_and_reads_are_refused() -> None:
    with pytest.raises(RegisterError):
        Register(address=70000)
    with pytest.raises(RegisterError):
        Register(address=1, scale=0)
    with pytest.raises(RegisterError):
        Register(address=1, min_value=10, max_value=0)
    with pytest.raises(RegisterError):
        decode(Register(address=1, data_type=DataType.INT32), [1])
    with pytest.raises(RegisterError):
        decode(Register(address=1), [70000])


# --- Modbus --------------------------------------------------------------------------


class FakeModbus:
    def __init__(self) -> None:
        self.registers: dict[int, int] = {}
        self.writes: list[tuple[int, int, list[int]]] = []
        self.fail = False
        self.ignore_writes = False

    async def write_registers(
        self, unit_id: int, address: int, values: Sequence[int]
    ) -> None:
        if self.fail:
            raise TimeoutError("no answer")
        self.writes.append((unit_id, address, list(values)))
        if not self.ignore_writes:
            for offset, word in enumerate(values):
                self.registers[address + offset] = word

    async def read_holding_registers(
        self, unit_id: int, address: int, count: int
    ) -> Sequence[int]:
        if self.fail:
            raise TimeoutError("no answer")
        return [self.registers.get(address + i, 0) for i in range(count)]


MODE = Register(address=100, data_type=DataType.UINT16)
PROFILE = ModbusProfile(
    name="example inverter",
    unit_id=3,
    battery_power=Register(address=200, scale=10, min_value=-5000, max_value=5000),
    enable=(RegisterWrite(register=MODE, value=1),),
    release=(RegisterWrite(register=MODE, value=0),),
)


def test_modbus_enables_remote_mode_once_writes_and_verifies() -> None:
    bus = FakeModbus()
    adapter = ModbusAdapter(PROFILE, bus)
    assert isinstance(adapter, DeviceAdapter)
    asyncio.run(adapter.async_send(BATTERY))
    asyncio.run(adapter.async_send(BATTERY))
    assert bus.writes[0] == (3, 100, [1])  # remote mode first
    assert bus.writes[1] == (3, 200, [0x10000 - 150])  # -1500 W in 10 W steps
    assert [w[1] for w in bus.writes].count(100) == 1  # enabled only once
    asyncio.run(adapter.async_release())
    assert bus.writes[-1] == (3, 100, [0])


def test_modbus_reports_every_failure_as_adapter_error() -> None:
    bus = FakeModbus()
    adapter = ModbusAdapter(PROFILE, bus)
    bus.fail = True
    with pytest.raises(AdapterError, match="write"):
        asyncio.run(adapter.async_send(BATTERY))
    bus.fail = False
    bus.ignore_writes = True  # the device silently keeps its old value
    with pytest.raises(AdapterError, match="instead of"):
        asyncio.run(adapter.async_send(BATTERY))
    with pytest.raises(AdapterError, match="refused before sending"):
        asyncio.run(
            adapter.async_send(
                DeviceCommand(kind=CommandKind.BATTERY_POWER, value_w=-9000)
            )
        )
    with pytest.raises(AdapterError, match="cannot set"):
        asyncio.run(
            adapter.async_send(DeviceCommand(kind=CommandKind.EV_LIMIT, value_w=1))
        )
    assert not adapter.supports(CommandKind.EV_LIMIT)


def test_modbus_profiles_and_settings_are_validated() -> None:
    with pytest.raises(ValueError, match="at least one"):
        ModbusProfile(name="empty")
    with pytest.raises(ValueError, match="unit_id"):
        ModbusProfile(name="x", unit_id=300, battery_power=Register(address=1))
    with pytest.raises(ValueError, match="host"):
        ModbusTcpSettings(host="")
    with pytest.raises(ValueError, match="port"):
        ModbusTcpSettings(host="inverter.local", port=0)
    with pytest.raises(ValueError, match="parity"):
        ModbusRtuSettings(port="/dev/ttyUSB0", parity="X")
    assert ModbusTcpSettings(host="192.168.1.50").port == 502
    assert ModbusRtuSettings(port="COM3").baudrate == 9600


# --- MQTT ----------------------------------------------------------------------------


class FakeMqtt:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, int, bool]] = []
        self.fail = False

    async def publish(self, topic: str, payload: str, qos: int, retain: bool) -> None:
        if self.fail:
            raise ConnectionError("broker gone")
        self.messages.append((topic, payload, qos, retain))


def test_mqtt_publishes_plain_and_json_without_retain() -> None:
    client = FakeMqtt()
    profile = MqttProfile(
        name="esp battery",
        battery_power=MqttSetPoint(topic="home/battery/set", invert_sign=True),
        ev_limit=MqttSetPoint(
            topic="evcc/loadpoints/1/maxCurrent/set",
            payload_format=PayloadFormat.JSON,
            json_key="power_kw",
            scale=1000,
            decimals=1,
        ),
        release_topic="home/battery/mode/set",
    )
    adapter = MqttAdapter(profile, client)
    asyncio.run(adapter.async_send(BATTERY))
    asyncio.run(
        adapter.async_send(DeviceCommand(kind=CommandKind.EV_LIMIT, value_w=3700))
    )
    asyncio.run(adapter.async_release())
    assert client.messages[0] == ("home/battery/set", "1500", 1, False)
    topic, payload, _qos, _retain = client.messages[1]
    assert topic == "evcc/loadpoints/1/maxCurrent/set"
    assert json.loads(payload) == {"power_kw": 3.7}
    assert client.messages[2] == ("home/battery/mode/set", "auto", 1, False)
    assert all(m[3] is False for m in client.messages)  # never retained


def test_mqtt_failures_and_bad_profiles() -> None:
    client = FakeMqtt()
    profile = MqttProfile(
        name="x",
        battery_power=MqttSetPoint(topic="a/b", min_value=-3000, max_value=3000),
    )
    adapter = MqttAdapter(profile, client)
    client.fail = True
    with pytest.raises(AdapterError, match="publish"):
        asyncio.run(adapter.async_send(BATTERY))
    client.fail = False
    with pytest.raises(AdapterError, match="minimum"):
        asyncio.run(
            adapter.async_send(
                DeviceCommand(kind=CommandKind.BATTERY_POWER, value_w=-4000)
            )
        )
    with pytest.raises(ValueError, match="wildcards"):
        MqttSetPoint(topic="home/#")
    with pytest.raises(ValueError, match="at least one"):
        MqttProfile(name="empty")
    with pytest.raises(ValueError, match="qos"):
        MqttProfile(name="x", battery_power=MqttSetPoint(topic="a"), qos=3)


def test_every_adapter_implements_the_protocol() -> None:
    adapters: list[object] = [
        SimulatedAdapter(),
        ModbusAdapter(PROFILE, FakeModbus()),
        MqttAdapter(
            MqttProfile(name="x", battery_power=MqttSetPoint(topic="a")), FakeMqtt()
        ),
    ]
    for adapter in adapters:
        assert isinstance(adapter, DeviceAdapter)
    assert not SimulatedAdapter().is_real_hardware

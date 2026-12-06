"""Device adapters: the only layer that talks to hardware.

An adapter turns an already validated command (battery power, EV charging
limit) into whatever a concrete device understands: Modbus registers, MQTT
messages, or nothing at all for the simulated adapter. Devices differ
(register addresses, scaling, signs, word order, topics), so each device is
described by its own profile; nothing assumes identical registers.

Adapters never decide anything. Validation happens before them
(``safety.SafetyValidator``) and the decision to send at all is made by the
command gate (``control.CommandGate``).

Transports (a Modbus client, an MQTT client) are injected. The engine stays
pure Python without third-party dependencies; the Home Assistant integration
will provide the transports when real control is implemented.
"""

from .base import AdapterError, CommandKind, DeviceAdapter, DeviceCommand
from .modbus import (
    ModbusAdapter,
    ModbusProfile,
    ModbusRtuSettings,
    ModbusTcpSettings,
    ModbusTransport,
    RegisterWrite,
)
from .mqtt import MqttAdapter, MqttProfile, MqttPublisher, MqttSetPoint, PayloadFormat
from .registers import (
    DataType,
    Register,
    RegisterError,
    WordOrder,
    decode,
    encode,
)
from .simulated import SimulatedAdapter

__all__ = [
    "AdapterError",
    "CommandKind",
    "DataType",
    "DeviceAdapter",
    "DeviceCommand",
    "ModbusAdapter",
    "ModbusProfile",
    "ModbusRtuSettings",
    "ModbusTcpSettings",
    "ModbusTransport",
    "MqttAdapter",
    "MqttProfile",
    "MqttPublisher",
    "MqttSetPoint",
    "PayloadFormat",
    "Register",
    "RegisterError",
    "RegisterWrite",
    "SimulatedAdapter",
    "WordOrder",
    "decode",
    "encode",
]

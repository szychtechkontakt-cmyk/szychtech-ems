"""Description and encoding of Modbus registers, per device.

Inverters and chargers disagree on almost everything: addresses, 16 or 32 bit
values, signed or unsigned, scale (W, 10 W, 0.1 kW, A), the sign of battery
power and the order of the two words of a 32 bit value. A ``Register``
captures all of it, so one generic adapter can drive different devices
through different profiles. Every register also carries the physical range
the device accepts; values outside it are refused before anything is sent.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class RegisterError(ValueError):
    """A value cannot be represented in, or read from, a register."""


class DataType(StrEnum):
    INT16 = "int16"
    UINT16 = "uint16"
    INT32 = "int32"
    UINT32 = "uint32"

    @property
    def words(self) -> int:
        return 2 if self in (DataType.INT32, DataType.UINT32) else 1

    @property
    def signed(self) -> bool:
        return self in (DataType.INT16, DataType.INT32)

    @property
    def bounds(self) -> tuple[int, int]:
        bits = 16 * self.words
        if self.signed:
            return -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        return 0, (1 << bits) - 1


class WordOrder(StrEnum):
    """Order of the two 16 bit words of a 32 bit value."""

    BIG = "big"  # high word first (most devices)
    LITTLE = "little"  # low word first


@dataclass(frozen=True, slots=True, kw_only=True)
class Register:
    """One holding register (or register pair) of one device.

    ``scale`` converts the raw integer into the physical unit:
    ``physical = raw * scale`` (for example 10 for a register in 10 W steps,
    0.1 for one in 0.1 W). ``invert_sign`` is for devices that count battery
    discharging as positive. ``min_value``/``max_value`` bound the physical
    value the device may be given.
    """

    address: int
    data_type: DataType = DataType.INT16
    scale: float = 1.0
    invert_sign: bool = False
    word_order: WordOrder = WordOrder.BIG
    min_value: float | None = None
    max_value: float | None = None

    def __post_init__(self) -> None:
        if not 0 <= self.address <= 0xFFFF:
            raise RegisterError("address must be within 0..65535")
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise RegisterError("scale must be a positive number")
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise RegisterError("min_value must not exceed max_value")


def encode(register: Register, value: float) -> tuple[int, ...]:
    """Physical ``value`` as the 16 bit words to write into ``register``."""
    if not math.isfinite(value):
        raise RegisterError("value must be finite")
    if register.min_value is not None and value < register.min_value:
        raise RegisterError(f"{value} is below the device minimum {register.min_value}")
    if register.max_value is not None and value > register.max_value:
        raise RegisterError(f"{value} is above the device maximum {register.max_value}")
    signed_value = -value if register.invert_sign else value
    raw = round(signed_value / register.scale)
    low, high = register.data_type.bounds
    if not low <= raw <= high:
        raise RegisterError(f"{value} does not fit a {register.data_type} register")
    if register.data_type.words == 1:
        return (raw & 0xFFFF,)
    unsigned = raw & 0xFFFFFFFF
    high_word, low_word = unsigned >> 16, unsigned & 0xFFFF
    if register.word_order is WordOrder.BIG:
        return (high_word, low_word)
    return (low_word, high_word)


def decode(register: Register, words: tuple[int, ...] | list[int]) -> float:
    """Physical value of the 16 bit ``words`` read from ``register``."""
    expected = register.data_type.words
    if len(words) != expected:
        raise RegisterError(f"expected {expected} word(s), got {len(words)}")
    if any(not 0 <= w <= 0xFFFF for w in words):
        raise RegisterError("register words must be within 0..65535")
    if expected == 1:
        raw = words[0]
        if register.data_type.signed and raw >= 0x8000:
            raw -= 0x10000
    else:
        high_word, low_word = (
            (words[0], words[1])
            if register.word_order is WordOrder.BIG
            else (words[1], words[0])
        )
        raw = (high_word << 16) | low_word
        if register.data_type.signed and raw >= 0x80000000:
            raw -= 0x100000000
    value = raw * register.scale
    return -value if register.invert_sign else value

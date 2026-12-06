"""Translations stay complete and consistent with the enums in const.py.

Runs without Home Assistant: const.py is imported as a top-level module
(pythonpath in pyproject.toml) and must not import Home Assistant itself.
"""

from __future__ import annotations

import ast
import json
from enum import StrEnum
from pathlib import Path
from typing import Any

import pytest

from const import EmsStatus, OperatingMode, SourceMode
from engine.control import ControlMode, GateState
from engine.optimizer import Strategy
from engine.reasons import ReasonCode
from engine.safety import Verdict
from engine.simulator import SimulationStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "szychtech_ems"
STRINGS = INTEGRATION_DIR / "strings.json"
TRANSLATIONS = INTEGRATION_DIR / "translations"


def _load(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _flatten(tree: dict[str, Any], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in tree.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{path}."))
        else:
            flat[path] = value
    return flat


def test_const_has_no_home_assistant_imports() -> None:
    tree = ast.parse((INTEGRATION_DIR / "const.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        assert not any(name.startswith("homeassistant") for name in names)


def test_english_translation_equals_strings() -> None:
    assert _load(TRANSLATIONS / "en.json") == _load(STRINGS)


@pytest.mark.parametrize("language", ["en", "pl"])
def test_translation_has_all_keys(language: str) -> None:
    expected = _flatten(_load(STRINGS)).keys()
    actual = _flatten(_load(TRANSLATIONS / f"{language}.json"))
    assert actual.keys() == expected
    assert all(text.strip() for text in actual.values())


@pytest.mark.parametrize(
    ("translation_key", "enum"),
    [
        ("status", EmsStatus),
        ("operating_mode", OperatingMode),
        ("source_mode", SourceMode),
        ("simulation_status", SimulationStatus),
    ],
)
def test_enum_sensor_states_are_translated(
    translation_key: str, enum: type[StrEnum]
) -> None:
    states = _load(STRINGS)["entity"]["sensor"][translation_key]["state"]
    assert set(states) == {member.value for member in enum}


def test_recommendation_states_cover_all_reason_codes() -> None:
    states = _load(STRINGS)["entity"]["sensor"]["recommendation"]["state"]
    assert set(states) == {code.value for code in ReasonCode}


def test_strategy_select_states_are_translated() -> None:
    states = _load(STRINGS)["entity"]["select"]["strategy"]["state"]
    assert set(states) == {strategy.value for strategy in Strategy}


def test_operating_modes_match_the_engine_control_modes() -> None:
    assert {m.value for m in OperatingMode} == {m.value for m in ControlMode}


def test_control_state_and_mode_states_are_translated() -> None:
    entity = _load(STRINGS)["entity"]
    assert set(entity["sensor"]["control_state"]["state"]) == {
        state.value for state in GateState
    }
    # Real control is not selectable in this version, so it has no option text.
    selectable = {m.value for m in ControlMode} - {ControlMode.REAL_CONTROL.value}
    assert set(entity["select"]["control_mode"]["state"]) == selectable
    assert entity["switch"]["manual_stop"]["name"]


def test_safety_check_states_are_translated() -> None:
    states = _load(STRINGS)["entity"]["sensor"]["safety_check"]["state"]
    assert set(states) == {v.value for v in Verdict} | {"no_command"}


def test_source_mode_selector_options_are_translated() -> None:
    options = _load(STRINGS)["selector"]["source_mode"]["options"]
    assert set(options) == {mode.value for mode in SourceMode}

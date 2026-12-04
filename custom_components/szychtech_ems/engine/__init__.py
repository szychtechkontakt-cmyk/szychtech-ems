"""SzychTech EMS engine - pure Python, independent of Home Assistant.

Everything that computes energy flows lives here: the shared data model
(``EnergySnapshot``), unit handling, the simulator, optimisation strategies,
the optimiser and the safety validator.

Boundary rules (enforced by ``tests/unit/test_engine_boundary.py``):

* only the Python standard library may be imported,
* internal imports must be relative and stay inside ``engine``,
* no ``homeassistant`` imports, no network access, no external AI models.

The engine is deterministic: the current time is always passed in by the
caller, never read from the system clock.
"""

from __future__ import annotations

ENGINE_API_VERSION = 1
"""Version of the engine's public API, bumped on breaking changes."""

__all__ = ["ENGINE_API_VERSION"]

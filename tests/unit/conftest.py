"""Shared settings for the pure-Python engine tests."""

import sys
from pathlib import Path

from hypothesis import settings

# Engine modules are imported top-level (``engine``, ``const``, ``dashboard``,
# ``flow_svg``). The directory goes to the END of sys.path, so the standard
# library wins: the platform module select.py must never shadow the stdlib
# ``select`` that asyncio needs.
INTEGRATION_DIR = str(
    Path(__file__).resolve().parents[2] / "custom_components" / "szychtech_ems"
)
if INTEGRATION_DIR not in sys.path:
    sys.path.append(INTEGRATION_DIR)

# Wall-clock deadlines make property tests flaky on busy machines and shared
# CI runners; correctness, not speed, is what these tests check.
settings.register_profile("szychtech", deadline=None)
settings.load_profile("szychtech")

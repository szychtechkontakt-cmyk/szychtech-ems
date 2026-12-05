"""Shared settings for the pure-Python engine tests."""

from hypothesis import settings

# Wall-clock deadlines make property tests flaky on busy machines and shared
# CI runners; correctness, not speed, is what these tests check.
settings.register_profile("szychtech", deadline=None)
settings.load_profile("szychtech")

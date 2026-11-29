"""Shared test setup: keep the unit suite fast and fully offline.

The audit layer paces repeat requests to one host and consults robots.txt; both
are right in production and pure friction in tests, so they are neutralised here.
Tests that exercise them explicitly re-enable what they need.
"""

import pytest

from leadgen import audit, robots


@pytest.fixture(autouse=True)
def _fast_polite_layer(monkeypatch):
    monkeypatch.setattr(audit._LIMITER, "min_interval_s", 0.0)
    monkeypatch.setattr(robots, "allowed", lambda url, ua=None: True)
    yield

"""Tests for vectorized chart-service helpers and equivalence."""
from __future__ import annotations

import math

import numpy as np

from services.option_symbol_service import (
    find_atm_strike_from_actual,
    find_atm_strikes_from_actual,
)


def test_find_atm_strikes_matches_scalar_exactly():
    strikes = [22000.0, 22050.0, 22100.0, 22150.0, 22200.0]
    closes = [
        21900.0,
        22000.0,
        22025.0,  # exact midpoint -> smaller strike (22000.0)
        22025.1,
        22075.0,  # exact midpoint -> 22050.0
        22300.0,
        float("nan"),
        float("inf"),
    ]
    expected = [find_atm_strike_from_actual(c, strikes) for c in closes]
    actual = find_atm_strikes_from_actual(np.array(closes), strikes)
    assert actual == expected


def test_find_atm_strikes_empty_cases():
    assert find_atm_strikes_from_actual([], [100.0, 200.0]) == []
    assert find_atm_strikes_from_actual([100.0, 150.0], []) == [None, None]
    out = find_atm_strikes_from_actual([100.0, math.nan], [100.0, 200.0])
    assert out == [100.0, None]


def test_chart_services_import_cleanly():
    import services.custom_straddle_service
    import services.multi_strike_oi_service
    import services.straddle_chart_service
    import services.strategy_chart_service

"""B.9's rounding (rounding.py): half up in decimal, where Python's round() of a float is off at an
exact half. The expected values are written by hand from the rule."""

import math
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.rounding import fraction_half_up, half_up_places
from backend.service.scoring import thousandths
from crowd.reputation import reputation


@pytest.mark.parametrize(
    "x, places, expected",
    [
        # Python's round() gives 1.03, 0.0001, 0.2, 10.2 and 0.0: the float lies just under the
        # half, or the half goes to the even neighbour.
        (1.035, 2, 1.04),
        (0.00015, 4, 0.0002),
        (0.25, 1, 0.3),
        (10.25, 1, 10.3),
        (0.5, 0, 1.0),
        # Not a half: the nearer neighbour.
        (1.0349999, 2, 1.03),
        (1.0350001, 2, 1.04),
        (0.00005, 4, 0.0001),
        (0.00004999, 4, 0.0),
        (1e-05, 4, 0.0),
        # Nothing to round.
        (0, 2, 0.0),
        (100.0, 1, 100.0),
        (99.95, 1, 100.0),
    ],
)
def test_a_float_is_rounded_half_up_as_the_decimal_it_is_written_as(x, places, expected):
    assert half_up_places(x, places) == expected


@pytest.mark.parametrize(
    "value, places, expected",
    [
        (Fraction(1035, 1000), 2, 1.04),
        (Fraction(900, 144), 1, 6.3),  # 6.25
        (Fraction(1, 3), 4, 0.3333),
        (Fraction(2, 3), 4, 0.6667),
        (Fraction(0), 2, 0.0),
        # One part in 10**30 under the half goes down: nothing is lost on the way.
        (Fraction(1035, 1000) - Fraction(1, 10**30), 2, 1.03),
    ],
)
def test_a_fraction_is_rounded_half_up_from_its_exact_value(value, places, expected):
    assert fraction_half_up(value, places) == expected


@pytest.mark.parametrize("right, wrong, expected", [(200, 198, 503), (202, 196, 508)])
def test_a_weight_at_an_exact_half_thousandth_goes_up(right, wrong, expected):
    """201/400 is 0.5025 and 203/400 is 0.5075; 1000 times either float is just under the half."""
    assert thousandths(reputation(right, wrong)) == expected


@settings(max_examples=300, deadline=None, derandomize=True)
@given(right=st.integers(0, 400), wrong=st.integers(0, 400))
def test_a_kept_reputation_is_the_exact_one_rounded_half_up(right, wrong):
    exact = Fraction(1000 * (right + 1), right + wrong + 2)
    assert thousandths(reputation(right, wrong)) == math.floor(exact + Fraction(1, 2))

import random

import pytest

from product_feed_gate import ean


@pytest.mark.parametrize("code", ["4006381333931", "5901234123457", "2001234567893"])
def test_known_codes_are_valid(code):
    assert ean.is_valid(code)


@pytest.mark.parametrize(
    "code", ["4006381333932", "400638133393", "40063813339310", "4006381333a31"]
)
def test_wrong_codes_are_invalid(code):
    assert not ean.is_valid(code)


def test_internal_codes_are_valid_and_in_reserved_range():
    rng = random.Random(1)
    for _ in range(1000):
        code = ean.internal_ean(rng)
        assert ean.is_valid(code)
        assert 200 <= int(code[:3]) <= 299


def test_wrong_check_digit_is_detected():
    code = ean.internal_ean(random.Random(2))
    assert not ean.is_valid(ean.with_wrong_check_digit(code))

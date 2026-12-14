"""The token counter port and its estimating implementation (task 1.12)."""

import pytest

from datadesk.shared.token_counting import EstimatingCounter, calibration_error


def test_estimate_is_length_over_ratio_plus_margin_rounded_up() -> None:
    counter = EstimatingCounter(chars_per_token=4.0, margin=0.25)
    assert counter.count("x" * 40) == 13  # 40 / 4 = 10, plus 25% = 12.5, rounded up
    assert counter.count("") == 0


def test_the_name_records_both_settings() -> None:
    assert EstimatingCounter().name == "estimate:3.5cpt+15%"


@pytest.mark.parametrize(("ratio", "margin"), [(0, 0.1), (-1, 0.1), (3.5, -0.1)])
def test_settings_must_make_sense(ratio: float, margin: float) -> None:
    with pytest.raises(ValueError):
        EstimatingCounter(chars_per_token=ratio, margin=margin)


def test_calibration_error_is_signed() -> None:
    assert calibration_error(110, 100) == pytest.approx(0.10)  # over: safe
    assert calibration_error(90, 100) == pytest.approx(-0.10)  # under: could overflow
    with pytest.raises(ValueError):
        calibration_error(10, 0)

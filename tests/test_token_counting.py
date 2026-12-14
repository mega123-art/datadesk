"""The token counter port and its estimating implementation (task 1.12)."""

import pytest

from datadesk.shared.token_counting import EstimatingCounter, calibration_error


def test_estimate_is_length_over_ratio_plus_margin_rounded_up() -> None:
    counter = EstimatingCounter(chars_per_token=4.0, margin=0.25)
    assert counter.count("x" * 40) == 13  # 40 / 4 = 10, plus 25% = 12.5, rounded up
    assert counter.count("") == 0


def test_the_name_records_both_settings() -> None:
    assert EstimatingCounter().name == "estimate:2.5cpt+15%"


@pytest.mark.parametrize(("ratio", "margin"), [(0, 0.1), (-1, 0.1), (3.5, -0.1)])
def test_settings_must_make_sense(ratio: float, margin: float) -> None:
    with pytest.raises(ValueError):
        EstimatingCounter(chars_per_token=ratio, margin=margin)


def test_calibration_error_is_signed() -> None:
    assert calibration_error(110, 100) == pytest.approx(0.10)  # over: safe
    assert calibration_error(90, 100) == pytest.approx(-0.10)  # under: could overflow
    with pytest.raises(ValueError):
        calibration_error(10, 0)


def test_measure_sends_the_real_request_and_reads_the_providers_count() -> None:
    from datadesk.llm.adapters.fake import FakeProvider
    from datadesk.shared.model_gateway import ModelResponse, ModelSpec, Usage
    from datadesk.shared.token_counting import measure

    provider = FakeProvider(
        [ModelResponse("ok", "fake", "m", Usage(50, 2, 0, 0.0001), "max_tokens")]
    )
    spec = ModelSpec("fake", "m", native_json_schema=True, accepts_temperature=False)
    counter = EstimatingCounter(chars_per_token=1.0, margin=0.0)
    result = measure(counter, provider, spec, "guide", "package text", "r1")

    request = provider.calls[0][1]
    assert request.system == "guide" and request.messages[0].content == "package text"
    assert request.max_output_tokens == 16  # cheap: the reply is not needed
    assert (result.estimated, result.actual, result.cost_usd) == (17, 50, 0.0001)
    assert result.error == pytest.approx((17 - 50) / 50)

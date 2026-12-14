"""Model gateway tests (task 1.5). Offline and free: providers are faked or stubbed.

The one live test runs only with DATADESK_LIVE_LLM=1, because it costs money.
"""

import json
import os
from functools import partial
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from datadesk.config import Settings
from datadesk.llm.adapters.anthropic import FALLBACK_BETA, AnthropicProvider
from datadesk.llm.adapters.fake import FakeProvider
from datadesk.llm.adapters.openrouter import OpenRouterProvider
from datadesk.llm.capabilities import model_spec
from datadesk.llm.factory import build_structured_model
from datadesk.llm.schema import strict_json_schema
from datadesk.llm.structured import StructuredGateway
from datadesk.memory.contracts import (
    CLAIM_EXTRACTION_V2,
    ClaimExtraction,
    check_claim_extraction,
)
from datadesk.shared.model_gateway import (
    Message,
    ModelCapabilityError,
    ModelOutputError,
    ModelProviderError,
    ModelRefusalError,
    ModelRequest,
    ModelResponse,
    Usage,
)

SOURCE = "Starting October 1, 2026, active customers exclude trial accounts."
CLAUDE = model_spec("anthropic", "claude-opus-5-5")
PROMPT_ONLY = model_spec("openrouter", "some/model")


def _claim(**changes: Any) -> dict[str, Any]:
    claim = {
        "statement": "Active customers exclude trial accounts from October 1, 2026.",
        "knowledge_type": "definition",
        "subject": "active customer",
        "subject_type": "business_concept",
        "predicate": "excludes",
        "value": "trial accounts",
        "unit": None,
        "valid_from": "2026-10-01",
        "valid_to": None,
        "qualifiers": [],
        "date_evidence": "Starting October 1, 2026",
        "epistemic_status": "observed",
        "evidence_quote": "active customers exclude trial accounts",
        "extraction_confidence": 0.95,
        "ambiguities": [],
    }
    return claim | changes


def _reply(*claims: dict[str, Any]) -> str:
    return json.dumps({"claims": list(claims)})


def _request(**changes: Any) -> ModelRequest:
    values: dict[str, Any] = {
        "task_type": "claim_extraction",
        "messages": (Message("user", SOURCE),),
        "prompt_version": "test-v1",
        "request_id": "r1",
        "response_contract": CLAIM_EXTRACTION_V2,
    }
    return ModelRequest(**(values | changes))


def _extract(provider: FakeProvider, spec=CLAUDE):  # type: ignore[no-untyped-def]
    gateway = StructuredGateway(provider, spec)
    return gateway.generate(
        _request(), ClaimExtraction, partial(check_claim_extraction, source_text=SOURCE)
    )


# ── strict schema ────────────────────────────────────────────────────────────


def test_strict_schema_is_closed_and_complete() -> None:
    schema = strict_json_schema(ClaimExtraction)
    assert "$defs" not in json.dumps(schema)
    claim = schema["properties"]["claims"]["items"]
    assert claim["additionalProperties"] is False
    assert set(claim["required"]) == set(claim["properties"])  # optional fields too
    assert "statement" in claim["properties"]
    assert claim["properties"]["qualifiers"]["items"]["additionalProperties"] is False


# ── three layers of validation ──────────────────────────────────────────────


def test_valid_reply_on_first_attempt_uses_native_schema() -> None:
    provider = FakeProvider([_reply(_claim())])
    result = _extract(provider)
    assert result.attempts == 1
    assert result.value.claims[0].predicate == "excludes"
    sent = provider.calls[0][1]
    assert sent.json_schema == strict_json_schema(ClaimExtraction)
    assert sent.response_contract == CLAIM_EXTRACTION_V2


@pytest.mark.parametrize(
    ("bad_reply", "layer"),
    [
        ('{"claims": [', "syntax"),  # broken JSON
        (_reply(_claim(epistemic_status="confirmed")), "schema"),  # extraction cannot confirm
        (_reply(_claim(evidence_quote="trials never count")), "meaning"),  # not in source
    ],
)
def test_each_layer_rejects_and_retries_with_feedback(bad_reply: str, layer: str) -> None:
    provider = FakeProvider([bad_reply, _reply(_claim())])
    result = _extract(provider)
    assert result.attempts == 2
    retry = provider.calls[1][1].messages
    assert retry[-2] == Message("assistant", bad_reply)
    assert retry[-1].role == "user" and f"- {layer}:" in retry[-1].content


def test_gives_up_after_max_attempts() -> None:
    bad = _reply(_claim(predicate="Excludes Trials"))
    provider = FakeProvider([bad, bad, bad])
    with pytest.raises(ModelOutputError, match="snake_case") as error:
        _extract(provider)
    assert len(error.value.responses) == 3


def test_refusal_and_truncation_are_not_retried() -> None:
    for stop, expected in (("refusal", ModelRefusalError), ("max_tokens", ModelOutputError)):
        provider = FakeProvider([ModelResponse("", "fake", "m", Usage(1, 1), stop)])
        with pytest.raises(expected):
            _extract(provider)
        assert len(provider.calls) == 1


def test_temperature_is_refused_before_calling_a_model_that_rejects_it() -> None:
    provider = FakeProvider([])
    gateway = StructuredGateway(provider, CLAUDE)
    with pytest.raises(ModelCapabilityError):
        gateway.generate(_request(temperature=0.2), ClaimExtraction)
    assert provider.calls == []


def test_prompt_only_model_gets_schema_in_instructions_and_fences_are_accepted() -> None:
    provider = FakeProvider(["```json\n" + _reply(_claim()) + "\n```"])
    result = _extract(provider, PROMPT_ONLY)
    sent = provider.calls[0][1]
    assert sent.json_schema is None
    assert sent.system is not None and '"additionalProperties": false' in sent.system
    assert result.attempts == 1


# ── claim extraction meaning checks ─────────────────────────────────────────


def test_claim_extraction_checks() -> None:
    def problems(*claims: dict[str, Any]) -> list[str]:
        return check_claim_extraction(ClaimExtraction.model_validate({"claims": claims}), SOURCE)

    assert problems(_claim()) == []
    assert problems(_claim(valid_to="2026-09-01"))  # ends before it starts
    assert problems(_claim(predicate="excludes trials"))
    assert problems(_claim(), _claim())  # duplicate


# ── Anthropic adapter (SDK client stubbed) ──────────────────────────────────


class _StubMessages:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text='{"claims": []}')],
            model="claude-opus-5-5",
            usage=SimpleNamespace(input_tokens=12, output_tokens=5),
            stop_reason="end_turn",
        )


def test_anthropic_adapter_request_and_response() -> None:
    stub = SimpleNamespace(messages=_StubMessages(), beta=SimpleNamespace(messages=_StubMessages()))
    request = _request(system="Extract claims.", json_schema={"type": "object"})
    response = AnthropicProvider(client=stub).complete(CLAUDE, request)

    sent = stub.beta.messages.kwargs  # Opus 5.5 has server-side fallbacks
    assert sent["output_config"] == {
        "format": {"type": "json_schema", "schema": {"type": "object"}}
    }
    assert sent["betas"] == [FALLBACK_BETA] and sent["fallbacks"] == "default"
    assert sent["system"] == "Extract claims." and "temperature" not in sent
    assert response == ModelResponse(
        '{"claims": []}', "anthropic", "claude-opus-5-5", Usage(12, 5), "end"
    )

    AnthropicProvider(client=stub).complete(model_spec("anthropic", "claude-haiku-5-5"), request)
    assert "fallbacks" not in stub.messages.kwargs  # no server-side fallback for Haiku


# ── OpenRouter adapter (HTTP mocked) ────────────────────────────────────────


def _openrouter(handler: Any) -> OpenRouterProvider:
    return OpenRouterProvider("key-1", httpx.Client(transport=httpx.MockTransport(handler)))


def test_openrouter_adapter_request_and_response() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "some/model",
                "choices": [{"message": {"content": "{}"}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    spec = model_spec("openrouter", "some/model")
    request = _request(system="sys", json_schema={"type": "object"})
    response = _openrouter(handler).complete(spec, request)

    assert seen["auth"] == "Bearer key-1"
    body = seen["body"]
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["max_completion_tokens"] == 16000
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["provider"] == {"require_parameters": True}
    assert response.stop_reason == "max_tokens" and response.usage == Usage(7, 3)


def test_openrouter_reports_cached_tokens_and_cost() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "some/model",
                "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 900,
                    "completion_tokens": 40,
                    "prompt_tokens_details": {"cached_tokens": 600},
                    "cost": 0.00012,
                },
            },
        )

    response = _openrouter(handler).complete(model_spec("openrouter", "some/model"), _request())
    assert response.usage == Usage(900, 40, cached_input_tokens=600, cost_usd=0.00012)


def test_openrouter_errors_and_refusals() -> None:
    def failing(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"code": 429, "message": "slow down"}})

    with pytest.raises(ModelProviderError, match="429: slow down"):
        _openrouter(failing).complete(PROMPT_ONLY, _request())

    def refusing(_: httpx.Request) -> httpx.Response:
        message = {"content": None, "refusal": "no"}
        return httpx.Response(
            200, json={"choices": [{"message": message, "finish_reason": "stop"}]}
        )

    assert _openrouter(refusing).complete(PROMPT_ONLY, _request()).stop_reason == "refusal"


# ── composition ─────────────────────────────────────────────────────────────


def test_openrouter_needs_a_key() -> None:
    settings = Settings(model_provider="openrouter", model_name="some/model", _env_file=None)
    with pytest.raises(ModelCapabilityError, match="OPENROUTER_API_KEY"):
        build_structured_model(settings)


@pytest.mark.skipif(os.environ.get("DATADESK_LIVE_LLM") != "1", reason="set DATADESK_LIVE_LLM=1")
def test_live_claim_extraction() -> None:
    model = build_structured_model(Settings())
    result = model.generate(
        _request(system="Extract the business claims stated in the user's text."),
        ClaimExtraction,
        partial(check_claim_extraction, source_text=SOURCE),
    )
    assert result.value.claims

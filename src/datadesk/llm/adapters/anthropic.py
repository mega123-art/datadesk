"""Claude through the official Anthropic SDK (ADR-0003)."""

from typing import Any

import anthropic

from datadesk.shared.model_gateway import (
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    StopReason,
    Usage,
)

# On a safety refusal the API re-runs the request on a fallback model it picks.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end",
    "stop_sequence": "end",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, client: Any | None = None) -> None:
        # The zero-argument client finds credentials itself:
        # ANTHROPIC_API_KEY, or a profile from `ant auth login`.
        self._client = client if client is not None else anthropic.Anthropic()

    def complete(self, spec: ModelSpec, request: ModelRequest) -> ModelResponse:
        kwargs: dict[str, Any] = {
            "model": spec.model,
            "max_tokens": request.max_output_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        }
        if request.system:
            kwargs["system"] = request.system
        if request.json_schema is not None:
            kwargs["output_config"] = {
                "format": {"type": "json_schema", "schema": dict(request.json_schema)}
            }
        try:
            if spec.server_fallbacks:
                response = self._client.beta.messages.create(
                    **kwargs, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = self._client.messages.create(**kwargs)
        except anthropic.APIStatusError as error:
            raise ModelProviderError(
                f"anthropic HTTP {error.status_code}: {error.message}"
            ) from error
        except anthropic.APIConnectionError as error:
            raise ModelProviderError(f"anthropic unreachable: {error}") from error

        return ModelResponse(
            text="".join(block.text for block in response.content if block.type == "text"),
            provider=self.name,
            model=response.model,
            usage=Usage(
                response.usage.input_tokens,
                response.usage.output_tokens,
                getattr(response.usage, "cache_read_input_tokens", None) or 0,
            ),  # the Messages API reports tokens, not dollars
            stop_reason=_STOP_REASONS.get(response.stop_reason or "", "other"),
        )

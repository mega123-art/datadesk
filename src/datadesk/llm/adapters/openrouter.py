"""Many providers' models through OpenRouter's chat completions API.

Structured output is requested only when the model spec says it is supported;
`provider.require_parameters` then stops OpenRouter from silently routing to a
provider that would ignore the schema. Our own validation runs either way.
"""

from typing import Any

import httpx

from datadesk.shared.model_gateway import (
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    StopReason,
    Usage,
)

URL = "https://openrouter.ai/api/v1/chat/completions"

_STOP_REASONS: dict[str, StopReason] = {
    "stop": "end",
    "length": "max_tokens",
    "content_filter": "refusal",
    "error": "error",
}


class OpenRouterProvider:
    name = "openrouter"

    def __init__(self, api_key: str, client: httpx.Client | None = None) -> None:
        self._api_key = api_key
        self._client = client if client is not None else httpx.Client(timeout=600.0)

    def complete(self, spec: ModelSpec, request: ModelRequest) -> ModelResponse:
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages += [{"role": m.role, "content": m.content} for m in request.messages]
        body: dict[str, Any] = {
            "model": spec.model,
            "messages": messages,
            "max_completion_tokens": request.max_output_tokens,
        }
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.response_contract or "response",
                    "strict": True,
                    "schema": dict(request.json_schema),
                },
            }
            body["provider"] = {"require_parameters": True}

        try:
            response = self._client.post(
                URL, json=body, headers={"Authorization": f"Bearer {self._api_key}"}
            )
        except httpx.HTTPError as error:
            raise ModelProviderError(f"openrouter unreachable: {error}") from error
        data = _json(response)
        if response.status_code != 200 or "error" in data:
            message = (data.get("error") or {}).get("message", response.text[:200])
            raise ModelProviderError(f"openrouter HTTP {response.status_code}: {message}")

        choice = data["choices"][0]
        message_body = choice.get("message") or {}
        stop = _STOP_REASONS.get(choice.get("finish_reason") or "", "other")
        if message_body.get("refusal"):
            stop = "refusal"
        if stop == "error":
            raise ModelProviderError("openrouter: the provider failed while generating")
        usage = data.get("usage") or {}
        return ModelResponse(
            text=_text(message_body.get("content")),
            provider=self.name,
            model=data.get("model", spec.model),
            usage=Usage(
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
                (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
                usage.get("cost"),  # OpenRouter reports the charge in US dollars
            ),
            stop_reason=stop,
        )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _text(content: Any) -> str:
    """Content may be a string, a list of parts, or null."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""

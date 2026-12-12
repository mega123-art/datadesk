"""Structured model calls with three layers of validation (blueprint L57679-57705).

1. Syntax: is the reply well-formed JSON?
2. Schema: does it match the Pydantic contract?
3. Meaning: does it satisfy DataDesk's own rules (a check function)?

A failed reply is sent back with the problems, up to `max_attempts` in total.
Refusals and truncated replies are not retried: the same request would fail again.
"""

import json
from dataclasses import replace

from pydantic import ValidationError

from datadesk.llm.schema import strict_json_schema
from datadesk.shared.model_gateway import (
    Message,
    ModelCapabilityError,
    ModelOutputError,
    ModelProvider,
    ModelRefusalError,
    ModelRequest,
    ModelResponse,
    ModelSpec,
    SemanticCheck,
    StructuredResult,
    T,
)

_FENCE = "```"


class StructuredGateway:
    def __init__(self, provider: ModelProvider, spec: ModelSpec, max_attempts: int = 3) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._provider = provider
        self._spec = spec
        self._max_attempts = max_attempts

    def generate(
        self,
        request: ModelRequest,
        contract: type[T],
        check: SemanticCheck[T] | None = None,
    ) -> StructuredResult[T]:
        if request.temperature is not None and not self._spec.accepts_temperature:
            raise ModelCapabilityError(f"{self._spec.model} does not accept a temperature")

        request = self._with_contract(request, contract)
        responses: list[ModelResponse] = []
        problems: list[str] = []
        for _ in range(self._max_attempts):
            response = self._provider.complete(self._spec, request)
            responses.append(response)
            if response.stop_reason == "refusal":
                raise ModelRefusalError(f"{response.model} declined the request")
            if response.stop_reason == "max_tokens":
                raise ModelOutputError(["reply cut off at the output limit"], tuple(responses))

            value, problems = _validate(response.text, contract, check)
            if value is not None:
                return StructuredResult(value=value, responses=tuple(responses))
            request = replace(
                request,
                messages=request.messages
                + (
                    Message("assistant", response.text),
                    Message("user", _correction(problems)),
                ),
            )
        raise ModelOutputError(problems, tuple(responses))

    def _with_contract(self, request: ModelRequest, contract: type[T]) -> ModelRequest:
        schema = strict_json_schema(contract)
        name = request.response_contract or contract.__name__
        if self._spec.native_json_schema:
            return replace(request, response_contract=name, json_schema=schema)
        # No constrained output: describe the schema; validation still decides.
        instruction = (
            "Reply with only a JSON object, no other text, matching this JSON Schema:\n"
            + json.dumps(schema)
        )
        system = f"{request.system}\n\n{instruction}" if request.system else instruction
        return replace(request, response_contract=name, system=system, json_schema=None)


def _validate(
    text: str, contract: type[T], check: SemanticCheck[T] | None
) -> tuple[T | None, list[str]]:
    try:
        data = json.loads(_strip_fence(text))
    except json.JSONDecodeError as error:
        return None, [f"syntax: {error.msg} at position {error.pos}"]
    try:
        value = contract.model_validate(data)
    except ValidationError as error:
        return None, [
            f"schema: {'.'.join(str(part) for part in issue['loc']) or '(root)'}: {issue['msg']}"
            for issue in error.errors()
        ]
    meaning = check(value) if check else []
    if meaning:
        return None, [f"meaning: {problem}" for problem in meaning]
    return value, []


def _strip_fence(text: str) -> str:
    """Accept a reply wrapped in a ``` code fence, which prompt-only models often add."""
    stripped = text.strip()
    if stripped.startswith(_FENCE) and stripped.endswith(_FENCE):
        stripped = stripped[len(_FENCE) : -len(_FENCE)]
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
    return stripped


def _correction(problems: list[str]) -> str:
    listed = "\n".join(f"- {problem}" for problem in problems)
    return f"Your previous reply failed validation:\n{listed}\nReturn a corrected JSON object only."

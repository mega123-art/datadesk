"""The model gateway port: how any part of DataDesk talks to a language model.

Blueprint 10.5 §3 (L57245-57363) and §7 (L57600-57707). Domains depend on these
types only; provider SDKs and HTTP live in `datadesk.llm`, behind this boundary.
No domain ever builds a provider-specific message.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

Role = Literal["user", "assistant"]
StopReason = Literal["end", "max_tokens", "refusal", "error", "other"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class ModelSpec:
    """One model and what it can do. Capabilities are explicit, never assumed."""

    provider: str
    model: str
    native_json_schema: bool  # can the provider constrain output to a JSON schema?
    accepts_temperature: bool  # current Claude models reject sampling settings
    server_fallbacks: bool = False  # provider re-runs a refused request on another model


@dataclass(frozen=True)
class ModelRequest:
    """A provider-independent request. The gateway fills in `json_schema`."""

    task_type: str
    messages: tuple[Message, ...]
    prompt_version: str
    request_id: str
    system: str | None = None
    max_output_tokens: int = 16000
    temperature: float | None = None
    response_contract: str | None = None
    json_schema: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # the provider's own count (its native tokenizer)
    output_tokens: int
    cached_input_tokens: int = 0  # part of the input read from the provider's prompt cache
    cost_usd: float | None = None  # only when the provider reports it; never estimated here


@dataclass(frozen=True)
class ModelResponse:
    """A normalised reply. `model` is the model that actually served it."""

    text: str
    provider: str
    model: str
    usage: Usage
    stop_reason: StopReason


class ModelProvider(Protocol):
    """One adapter per provider (Anthropic, OpenRouter, fake)."""

    name: str

    def complete(self, spec: ModelSpec, request: ModelRequest) -> ModelResponse: ...


T = TypeVar("T", bound=BaseModel)

# Layer 3 of validation: returns the problems found; an empty list means valid.
SemanticCheck = Callable[[T], list[str]]


@dataclass(frozen=True)
class StructuredResult[V: BaseModel]:
    value: V
    responses: tuple[ModelResponse, ...] = field(default_factory=tuple)

    @property
    def attempts(self) -> int:
        return len(self.responses)


class StructuredModel(Protocol):
    """Ask for a reply that must pass syntax, schema and meaning checks."""

    def generate(
        self,
        request: ModelRequest,
        contract: type[T],
        check: SemanticCheck[T] | None = None,
    ) -> StructuredResult[T]: ...


class ModelError(Exception):
    """Base class for every model gateway failure."""


class ModelProviderError(ModelError):
    """The provider could not be reached or returned an error."""


class ModelCapabilityError(ModelError):
    """The request needs something the chosen model cannot do."""


class ModelRefusalError(ModelError):
    """The model (and any server-side fallback) declined the request."""


class ModelOutputError(ModelError):
    """No reply passed validation within the allowed attempts."""

    def __init__(self, problems: list[str], responses: tuple[ModelResponse, ...]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems
        self.responses = responses

"""Counting tokens for context budgets (task 1.12, ADR-0003 "Context assembly").

A budget must be checked before a request is sent. OpenRouter has no counting
endpoint; it reports the model's own count only after a call. So the default
counter estimates from text length, with a safety margin, and real counts are
used to measure how far off the estimate is (`calibration_error`).
"""

import math
from dataclasses import dataclass
from typing import Protocol

from datadesk.shared.model_gateway import Message, ModelProvider, ModelRequest, ModelSpec


class TokenCounter(Protocol):
    name: str  # recorded with every package, so a budget can be traced to its counter

    def count(self, text: str) -> int: ...


@dataclass(frozen=True)
class EstimatingCounter:
    """Characters divided by an assumed characters-per-token, plus a margin, rounded up.
    The ratio is a measurement to correct; the margin is a policy (overcount, never
    overflow). Both are in the name, so a changed setting shows in every trace."""

    # Measured 2026-12-15 against Claude Haiku 5.5 through OpenRouter: plain English 2.85,
    # a rendered context package (dates, symbols, brackets) about 2.5. 3.5 undercounted.
    chars_per_token: float = 2.5
    margin: float = 0.15

    def __post_init__(self) -> None:
        if self.chars_per_token <= 0 or self.margin < 0:
            raise ValueError("chars_per_token must be positive and margin not negative")

    @property
    def name(self) -> str:
        return f"estimate:{self.chars_per_token}cpt+{self.margin:.0%}"

    def count(self, text: str) -> int:
        if not text:
            return 0
        return math.ceil(len(text) / self.chars_per_token * (1 + self.margin))


def calibration_error(estimated: int, actual: int) -> float:
    """How far an estimate was from the provider's real count, as a share of the real
    count: +0.10 means 10% over (safe), -0.10 means 10% under (could overflow)."""
    if actual <= 0:
        raise ValueError("the real count must be positive")
    return (estimated - actual) / actual


@dataclass(frozen=True)
class Measurement:
    """Our estimate next to the provider's own count of the same request."""

    estimated: int
    actual: int  # the provider's input tokens: includes a few tokens of chat framing
    model: str
    cost_usd: float | None

    @property
    def error(self) -> float:
        return calibration_error(self.estimated, self.actual)


def measure(
    counter: TokenCounter,
    provider: ModelProvider,
    spec: ModelSpec,
    system: str,
    user: str,
    request_id: str,
) -> Measurement:
    """Send the real request with the reply capped at a few tokens and read back the
    provider's count of the input. Costs one small call."""
    response = provider.complete(
        spec,
        ModelRequest(
            task_type="token_measure",
            messages=(Message("user", user),),
            prompt_version="measure-v1",
            request_id=request_id,
            system=system,
            max_output_tokens=16,
        ),
    )
    return Measurement(
        estimated=counter.count(system) + counter.count(user),
        actual=response.usage.input_tokens,
        model=response.model,
        cost_usd=response.usage.cost_usd,
    )

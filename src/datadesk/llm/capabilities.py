"""What each known model can do (blueprint 10.5 §3B: model registry; ADR-0003).

Unknown models get the most cautious capabilities: no native schema, no
sampling settings. Per-task routing between models arrives in task 2.6.
"""

from datadesk.shared.model_gateway import ModelSpec

KNOWN_MODELS = {
    ("anthropic", "claude-opus-5-5"): ModelSpec(
        "anthropic",
        "claude-opus-5-5",
        native_json_schema=True,
        accepts_temperature=False,
        server_fallbacks=True,
    ),
    ("anthropic", "claude-sonnet-5-5"): ModelSpec(
        "anthropic",
        "claude-sonnet-5-5",
        native_json_schema=True,
        accepts_temperature=False,
        server_fallbacks=True,
    ),
    ("anthropic", "claude-haiku-5-5"): ModelSpec(
        "anthropic",
        "claude-haiku-5-5",
        native_json_schema=True,
        accepts_temperature=False,
    ),
    # The cheap default for development through OpenRouter (ADR-0003 update, task 1.10).
    ("openrouter", "anthropic/claude-haiku-5.5"): ModelSpec(
        "openrouter",
        "anthropic/claude-haiku-5.5",
        native_json_schema=True,
        accepts_temperature=False,
    ),
}


def model_spec(provider: str, model: str) -> ModelSpec:
    return KNOWN_MODELS.get(
        (provider, model),
        ModelSpec(provider, model, native_json_schema=False, accepts_temperature=False),
    )

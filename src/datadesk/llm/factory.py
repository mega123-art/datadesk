"""Build the configured structured model from settings (composition)."""

from datadesk.config import Settings
from datadesk.llm.adapters.anthropic import AnthropicProvider
from datadesk.llm.adapters.openrouter import OpenRouterProvider
from datadesk.llm.capabilities import model_spec
from datadesk.llm.structured import StructuredGateway
from datadesk.shared.model_gateway import ModelCapabilityError, ModelProvider


def build_structured_model(settings: Settings) -> StructuredGateway:
    provider: ModelProvider
    if settings.model_provider == "anthropic":
        provider = AnthropicProvider()
    else:
        if settings.openrouter_api_key is None:
            raise ModelCapabilityError("OPENROUTER_API_KEY is not set")
        provider = OpenRouterProvider(settings.openrouter_api_key.get_secret_value())
    return StructuredGateway(provider, model_spec(settings.model_provider, settings.model_name))

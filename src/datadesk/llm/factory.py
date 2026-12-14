"""Build the configured models from settings (composition)."""

from datadesk.config import Settings
from datadesk.llm.adapters.anthropic import AnthropicProvider
from datadesk.llm.adapters.openrouter import OpenRouterProvider
from datadesk.llm.adapters.voyage import VoyageEmbedder, VoyageHTTP, VoyageReranker
from datadesk.llm.capabilities import model_spec
from datadesk.llm.structured import StructuredGateway
from datadesk.shared.model_gateway import ModelCapabilityError, ModelProvider, ModelSpec
from datadesk.shared.retrieval_models import RetrievalModelError


def build_provider(settings: Settings) -> tuple[ModelProvider, ModelSpec]:
    """The configured provider and model, for plain calls (e.g. measuring tokens)."""
    provider: ModelProvider
    if settings.model_provider == "anthropic":
        provider = AnthropicProvider()
    else:
        if settings.openrouter_api_key is None:
            raise ModelCapabilityError("OPENROUTER_API_KEY is not set")
        provider = OpenRouterProvider(settings.openrouter_api_key.get_secret_value())
    return provider, model_spec(settings.model_provider, settings.model_name)


def build_structured_model(settings: Settings) -> StructuredGateway:
    return StructuredGateway(*build_provider(settings))


def build_retrieval_models(settings: Settings) -> tuple[VoyageEmbedder, VoyageReranker]:
    if settings.voyage_api_key is None:
        raise RetrievalModelError("DATADESK_VOYAGE_API_KEY is not set")
    http = VoyageHTTP(settings.voyage_api_key.get_secret_value(), settings.voyage_base_url)
    return (
        VoyageEmbedder(http, settings.embedding_model, settings.embedding_dimensions),
        VoyageReranker(http, settings.rerank_model),
    )

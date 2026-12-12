"""Provider selection. One place, driven by configuration."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.integrations.infrastructure.aws import AwsInfrastructureProvider
from app.integrations.infrastructure.base import InfrastructureProvider
from app.integrations.infrastructure.mock import MockInfrastructureProvider


@lru_cache
def get_infrastructure_provider() -> InfrastructureProvider:
    settings = get_settings()
    if settings.infrastructure_provider == "aws":
        return AwsInfrastructureProvider(region=settings.aws_region)
    return MockInfrastructureProvider()


def reset_provider_cache() -> None:
    get_infrastructure_provider.cache_clear()

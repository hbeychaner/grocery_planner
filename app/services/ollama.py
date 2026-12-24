"""Backwards-compatible re-exports for OllamaLLMService."""

from app.services.llm import (
    BaseLLMService,
    GeminiLLMService,
    OllamaLLMService,
    create_llm_service,
)

OllamaService = OllamaLLMService

__all__ = [
    "BaseLLMService",
    "GeminiLLMService",
    "OllamaLLMService",
    "OllamaService",
    "create_llm_service",
]

import os

from review.config import EXTRACTION_PROVIDER
from review.extraction.base import DocumentExtraction, ExtractionProvider


def get_provider(name: str = EXTRACTION_PROVIDER) -> ExtractionProvider:
    if name == "claude":
        from review.extraction.claude import ClaudeProvider

        return ClaudeProvider()
    if name == "openai":
        from review.extraction.openai_provider import OpenAIProvider

        return OpenAIProvider()
    if name == "hybrid":
        # References for the bundled PDFs, a live model for anything uploaded.
        from review.extraction.hybrid import HybridProvider

        live = get_provider("openai") if os.getenv("OPENAI_API_KEY") else None
        return HybridProvider(live)
    from review.extraction.mock import MockProvider

    return MockProvider()


__all__ = ["DocumentExtraction", "ExtractionProvider", "get_provider"]

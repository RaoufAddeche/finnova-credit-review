"""Claude vision provider. The PDFs are images, so the model reads them directly."""

import base64
from pathlib import Path

import anthropic

from review.config import CLAUDE_MODEL
from review.extraction.base import EXTRACTION_PROMPT, DocumentExtraction, ExtractionProvider


class ExtractionRefused(RuntimeError):
    """The model declined; the document is then marked unreadable for a human."""


class ClaudeProvider(ExtractionProvider):
    name = "claude"

    def __init__(self, model: str = CLAUDE_MODEL):
        self._client = anthropic.Anthropic()
        self._model = model

    def extract(self, pdf_path: Path) -> DocumentExtraction:
        data = base64.standard_b64encode(pdf_path.read_bytes()).decode()
        response = self._client.messages.parse(
            model=self._model,
            max_tokens=4000,
            # Transcription is easy for the model: low effort keeps it fast and cheap.
            output_config={"effort": "low"},
            system=EXTRACTION_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "document",
                            "source": {"type": "base64", "media_type": "application/pdf", "data": data},
                        },
                        {"type": "text", "text": "Transcribe this document."},
                    ],
                }
            ],
            output_format=DocumentExtraction,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise ExtractionRefused(pdf_path.name)
        return response.parsed_output

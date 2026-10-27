"""OpenAI provider — same contract, different vendor."""

import base64
import os
from pathlib import Path

from openai import OpenAI

from review.extraction.base import EXTRACTION_PROMPT, DocumentExtraction, ExtractionProvider


class OpenAIProvider(ExtractionProvider):
    name = "openai"

    def __init__(self, model: str | None = None):
        if not os.getenv("OPENAI_API_KEY"):
            raise ValueError(
                "OPENAI_API_KEY is required for EXTRACTION_PROVIDER=openai. "
                "Use EXTRACTION_PROVIDER=mock to run without a key."
            )
        self._client = OpenAI()
        self._model = model or os.getenv("OPENAI_MODEL", "gpt-4o")

    def extract(self, pdf_path: Path) -> DocumentExtraction:
        data = base64.standard_b64encode(pdf_path.read_bytes()).decode()
        completion = self._client.chat.completions.parse(
            model=self._model,
            messages=[
                {"role": "system", "content": EXTRACTION_PROMPT},
                {"role": "user", "content": [
                    {"type": "file", "file": {"filename": pdf_path.name, "file_data": f"data:application/pdf;base64,{data}"}},
                    {"type": "text", "text": "Transcribe this document."},
                ]},
            ],
            response_format=DocumentExtraction,
        )
        message = completion.choices[0].message
        if message.refusal or message.parsed is None:
            raise RuntimeError(f"extraction refused: {pdf_path.name}")
        return message.parsed

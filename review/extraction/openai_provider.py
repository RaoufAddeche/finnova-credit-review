"""OpenAI provider — same contract, different vendor."""

import base64
import os
import time
from pathlib import Path

from openai import OpenAI

from review.extraction.base import EXTRACTION_PROMPT, DocumentExtraction, ExtractionProvider

DEFAULT_MODEL = "gpt-5.5"


class OpenAIProvider(ExtractionProvider):
    name = "openai"

    def __init__(self, model: str | None = None):
        if not os.getenv("OPENAI_API_KEY"):
            raise ValueError(
                "OPENAI_API_KEY is required for EXTRACTION_PROVIDER=openai. "
                "Use EXTRACTION_PROVIDER=mock to run without a key."
            )
        self._client = OpenAI()
        self.model = model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL)
        # Last call's cost and latency, read by the evaluation harness.
        self.last_usage: dict = {}

    def extract(self, pdf_path: Path) -> DocumentExtraction:
        data = base64.standard_b64encode(pdf_path.read_bytes()).decode()
        options = {}
        if self.model.startswith(("gpt-5", "o3", "o4")):
            # Transcription needs no deliberation: low reasoning keeps it fast and cheap.
            options["reasoning_effort"] = "low"
        started = time.perf_counter()
        completion = self._client.chat.completions.parse(
            model=self.model,
            messages=[
                {"role": "system", "content": EXTRACTION_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "file",
                            "file": {"filename": pdf_path.name, "file_data": f"data:application/pdf;base64,{data}"},
                        },
                        {"type": "text", "text": "Transcribe this document."},
                    ],
                },
            ],
            response_format=DocumentExtraction,
            **options,
        )
        self.last_usage = {
            "seconds": time.perf_counter() - started,
            "input_tokens": completion.usage.prompt_tokens,
            "output_tokens": completion.usage.completion_tokens,
        }
        message = completion.choices[0].message
        if message.refusal or message.parsed is None:
            raise RuntimeError(f"extraction refused: {pdf_path.name}")
        return message.parsed

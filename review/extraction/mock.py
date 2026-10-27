"""Offline provider: replays transcriptions keyed by hand from the PDFs.

Same output schema as the Claude provider, so the rest of the pipeline cannot
tell them apart. It keeps the demo and the tests free, deterministic and
runnable without network access.
"""

import json
from pathlib import Path

from review.config import ROOT
from review.extraction.base import DocumentExtraction, ExtractionProvider

FIXTURES = ROOT / "fixtures" / "extractions.json"


class MockProvider(ExtractionProvider):
    name = "mock"

    def __init__(self, fixtures: Path = FIXTURES):
        self._data = json.loads(fixtures.read_text(encoding="utf-8"))

    def extract(self, pdf_path: Path) -> DocumentExtraction:
        return DocumentExtraction.model_validate(self._data[pdf_path.name])

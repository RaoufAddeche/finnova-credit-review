"""Demo provider: reference transcriptions for known files, a live model for the rest.

A file is "known" when its bytes match one of the reference documents, not its
name: an interviewer who edits a PDF and keeps the file name gets a real
extraction, never the stale reference. Live extractions are cached on disk by
content hash, so analysing the same upload twice costs one model call.
"""

import hashlib
import json
from pathlib import Path

from review.config import DOCUMENTS_DIR, ROOT
from review.extraction.base import DocumentExtraction, ExtractionProvider
from review.extraction.mock import FIXTURES

CACHE_DIR = ROOT / ".cache" / "extractions"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class UnknownDocument(RuntimeError):
    """No reference transcription and no live model configured."""


class HybridProvider(ExtractionProvider):
    def __init__(self, live: ExtractionProvider | None, fixtures: Path = FIXTURES, documents: Path = DOCUMENTS_DIR):
        reference = json.loads(fixtures.read_text(encoding="utf-8"))
        self._known = {
            sha256(documents / name): DocumentExtraction.model_validate(data)
            for name, data in reference.items()
            if (documents / name).exists()
        }
        self._live = live
        self.name = f"référence + {live.name} {getattr(live, 'model', '')}".strip() if live else "mock"

    def extract(self, pdf_path: Path) -> DocumentExtraction:
        digest = sha256(pdf_path)
        if digest in self._known:
            return self._known[digest]
        if self._live is None:
            raise UnknownDocument(pdf_path.name)
        cached = CACHE_DIR / f"{digest}.json"
        if cached.exists():
            return DocumentExtraction.model_validate_json(cached.read_text(encoding="utf-8"))
        data = self._live.extract(pdf_path)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cached.write_text(data.model_dump_json(), encoding="utf-8")
        return data

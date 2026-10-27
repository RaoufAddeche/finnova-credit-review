"""The demo provider: references for bundled PDFs, the live model for anything else."""

import shutil

import pytest

from review.config import DOCUMENTS_DIR
from review.extraction import hybrid
from review.extraction.base import DocumentExtraction, ExtractionProvider
from review.extraction.mock import MockProvider


class CountingModel(ExtractionProvider):
    name, model = "fake", "m1"

    def __init__(self):
        self.calls = 0

    def extract(self, pdf_path):
        self.calls += 1
        return MockProvider().extract(DOCUMENTS_DIR / "CR-101_bulletin_aout.pdf")


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(hybrid, "CACHE_DIR", tmp_path / "cache")
    return tmp_path


def test_bundled_pdf_uses_its_reference_without_calling_the_model(cache):
    model = CountingModel()
    data = hybrid.HybridProvider(model).extract(DOCUMENTS_DIR / "CR-202_releve_bancaire.pdf")
    assert data.iban == "BE68539007547035" and model.calls == 0


def test_renamed_bundled_pdf_is_still_recognised_by_content(cache):
    copy = cache / "renamed.pdf"
    shutil.copy(DOCUMENTS_DIR / "CR-202_releve_bancaire.pdf", copy)
    assert hybrid.HybridProvider(None).extract(copy).iban == "BE68539007547035"


def test_unknown_pdf_goes_to_the_model_once_then_to_the_cache(cache):
    pdf = cache / "new.pdf"
    pdf.write_bytes(b"%PDF-1.4 a document nobody has seen")
    model = CountingModel()
    provider = hybrid.HybridProvider(model)
    first, second = provider.extract(pdf), provider.extract(pdf)
    assert isinstance(first, DocumentExtraction) and first == second and model.calls == 1


def test_unknown_pdf_without_a_model_is_refused(cache):
    pdf = cache / "new.pdf"
    pdf.write_bytes(b"%PDF-1.4 unseen")
    with pytest.raises(hybrid.UnknownDocument):
        hybrid.HybridProvider(None).extract(pdf)

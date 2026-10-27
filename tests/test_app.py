"""The sandbox endpoint: a case that is not in the FinNova API."""

import json

import pytest
from fastapi.testclient import TestClient

from review import app as app_module
from review.extraction.mock import MockProvider
from tests.conftest import DB


@pytest.fixture
def api(client, monkeypatch):
    monkeypatch.setattr(app_module, "FinNovaClient", lambda: client)
    monkeypatch.setattr(app_module, "provider", lambda: MockProvider())
    return TestClient(app_module.app)


def payload(case_id):
    case = {k: v for k, v in DB[case_id].items() if k != "income_assignments"}
    return {"case": json.dumps(case), "income_assignments": json.dumps(DB[case_id]["income_assignments"])}


def test_json_only_what_if_reuses_bundled_pdfs(api):
    data = payload("CR-202")
    case = json.loads(data["case"])
    case["case_id"] = "CR-202-BIS"
    case["loan"]["monthly_instalment_eur"] = 400  # a cheaper loan
    data["case"] = json.dumps(case)
    review = api.post("/api/reviews", data=data).json()
    assert review["scenarios"][0]["remaining_living_eur"] == 1940
    assert any(d["reliability"] == "inconsistent" for d in review["documents"])


def test_missing_document_is_reported_not_fatal(api):
    data = payload("CR-101")
    case = json.loads(data["case"])
    case["documents"].append({"id": "DOC-X", "filename": "absent.pdf", "type": "payslip", "applicant_id": "AP-101"})
    data["case"] = json.dumps(case)
    review = api.post("/api/reviews", data=data).json()
    assert any(f["title"] == "Pièce absente : absent.pdf" for f in review["findings"])


def test_rejects_non_pdf_upload(api):
    response = api.post("/api/reviews", data=payload("CR-101"),
                        files=[("files", ("evil.pdf", b"<script>", "application/pdf"))])
    assert response.status_code == 422


def test_rejects_malformed_case(api):
    response = api.post("/api/reviews", data={"case": "{}", "income_assignments": "[]"})
    assert response.status_code == 422

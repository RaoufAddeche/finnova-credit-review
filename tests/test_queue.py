"""Cases added from the console: they join the queue for everyone, then can leave it."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review import app as app_module
from review import pipeline
from review.config import ROOT
from review.extraction.mock import MockProvider
from review.store import Store
from tests.test_workstation import as_user

SAMPLE = ROOT / "samples" / "CR-303"


@pytest.fixture
def api(client, monkeypatch, tmp_path):
    store = Store(tmp_path / "review.db")
    monkeypatch.setattr(app_module, "store", lambda: store)
    monkeypatch.setattr(app_module, "FinNovaClient", lambda: client)
    monkeypatch.setattr(pipeline, "FinNovaClient", lambda: client)
    monkeypatch.setattr(app_module, "provider", lambda: MockProvider())
    return TestClient(app_module.app)


def sample(case_id="CR-404"):
    case = json.loads((SAMPLE / "case.json").read_text(encoding="utf-8"))
    case["case_id"] = case_id
    case["documents"] = case["documents"][:1]  # one payslip, uploaded below
    data = {"case": json.dumps(case), "income_assignments": (SAMPLE / "income_assignments.json").read_text()}
    pdf = Path(SAMPLE / case["documents"][0]["filename"])
    return data, [("files", (pdf.name, pdf.read_bytes(), "application/pdf"))]


def test_added_case_joins_the_queue_with_its_author(api):
    data, files = sample()
    assert api.post("/api/cases", data=data, files=files, headers=as_user("sylvain")).status_code == 201
    rows = {r["case_id"]: r for r in api.get("/api/queue").json()}
    assert set(rows) == {"CR-101", "CR-202", "CR-404"}
    assert rows["CR-404"]["added_by"] == "sylvain" and rows["CR-101"]["added_by"] is None
    assert api.get("/api/reviews/CR-404").json()["incomes"][0]["retained_eur"] == 2900
    assert api.get("/api/cases/CR-404/workspace").json()["audit"][0]["event"] == "case_added"


def test_added_case_behaves_like_any_other(api):
    data, files = sample()
    api.post("/api/cases", data=data, files=files)
    decision = {"decision": "continue", "reason": "Dossier cohérent, poursuivre la revue"}
    assert api.post("/api/cases/CR-404/decision", json=decision).status_code == 200
    pdf = api.get(f"/api/cases/CR-404/documents/{files[0][1][0]}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert api.get("/api/cases/CR-404/raw").json()["case"]["case_id"] == "CR-404"


def test_duplicate_or_invalid_reference_is_refused(api):
    data, files = sample("CR-202")
    assert api.post("/api/cases", data=data, files=files).status_code == 409
    data, files = sample("../etc")
    assert api.post("/api/cases", data=data, files=files).status_code == 422


def test_removed_case_leaves_the_queue_but_keeps_its_audit(api):
    data, files = sample()
    api.post("/api/cases", data=data, files=files)
    assert api.delete("/api/cases/CR-404", headers=as_user("frederic")).status_code == 200
    assert "CR-404" not in {r["case_id"] for r in api.get("/api/queue").json()}
    assert [a["event"] for a in app_module.store().audit("CR-404")][:2] == ["case_removed", "case_added"]
    assert api.delete("/api/cases/CR-101").status_code == 403

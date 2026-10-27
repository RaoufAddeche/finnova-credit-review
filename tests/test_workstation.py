"""Decisions, actions, audit trail, the assistant's guardrails and the note."""

import base64

import pytest
from fastapi.testclient import TestClient

from review import app as app_module
from review.assistant import check
from review.extraction.mock import MockProvider
from review.store import Store


@pytest.fixture
def api(client, review, monkeypatch, tmp_path):
    store = Store(tmp_path / "review.db")
    monkeypatch.setattr(app_module, "store", lambda: store)
    monkeypatch.setattr(app_module, "review", review)
    monkeypatch.setattr(app_module, "FinNovaClient", lambda: client)
    monkeypatch.setattr(app_module, "provider", lambda: MockProvider())
    return TestClient(app_module.app)


def as_user(name):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:x".encode()).decode()}


def test_decision_requires_a_reason(api):
    response = api.post("/api/cases/CR-202/decision", json={"decision": "escalated", "reason": "ok"})
    assert response.status_code == 422


def test_decision_is_attributed_and_audited(api):
    reason = "Relevé incohérent, contrôle documentaire demandé"
    response = api.post(
        "/api/cases/CR-202/decision", json={"decision": "escalated", "reason": reason}, headers=as_user("frederic")
    )
    assert response.status_code == 200
    decision = response.json()
    assert decision["actor"] == "frederic" and decision["rules_version"] and decision["review_digest"]
    work = api.get("/api/cases/CR-202/workspace").json()
    assert work["audit"][0]["actor"] == "frederic" and reason in work["audit"][0]["detail"]
    queue = {row["case_id"]: row for row in api.get("/api/queue").json()}
    assert queue["CR-202"]["decision"]["decision"] == "escalated"
    assert queue["CR-202"]["stale_decision"] is False


def test_actions_are_persisted_and_unknown_ones_refused(api, review):
    text = review("CR-101").actions[0].text
    assert api.put("/api/cases/CR-101/actions", json={"text": text, "done": True}).status_code == 200
    assert any(s["done"] for s in api.get("/api/cases/CR-101/workspace").json()["actions"].values())
    assert api.put("/api/cases/CR-101/actions", json={"text": "inventée", "done": True}).status_code == 404


def test_note_contains_decision_and_digest(api):
    api.post("/api/cases/CR-101/decision", json={"decision": "continue", "reason": "Budget non respecté, voir montant"})
    html = api.get("/note/CR-101").text
    assert "Budget non respecté, voir montant" in html and "empreinte" in html


def test_assistant_guardrails_flag_invented_sources_and_verdicts(review):
    r = review("CR-202")
    _, warnings = check("Le relevé [DOC-B-REL] est incohérent.", r)
    assert warnings == []
    citations, warnings = check("Selon [DOC-ZZZ], c'est une fraude. Il faut refuser le crédit.", r)
    assert citations[0].valid is False
    assert len(warnings) == 3


def test_assistant_guardrails_read_real_citation_styles(review):
    r = review("CR-202")
    citations, warnings = check(
        "La revue ne permet pas de conclure à une fraude [DOC-B-ATT (CR-202_attestation_employeur.pdf)], "
        "voir [AS-TX-B2-07, AS-TX-B2-08] et le dossier [CR-202].",
        r,
    )
    assert [c.id for c in citations] == ["DOC-B-ATT", "AS-TX-B2-07", "AS-TX-B2-08", "CR-202"]
    assert all(c.valid for c in citations) and warnings == []


def test_assistant_answers_from_the_review(api, monkeypatch):
    seen = {}

    def fake_model(messages):
        seen["messages"] = messages
        return "Le crédit auto de 430 € n'apparaît que sur [DOC-B-REL]."

    monkeypatch.setattr(app_module, "assistant_model", lambda: (fake_model, "fake"))
    answer = api.post("/api/ask", json={"case_id": "CR-202", "question": "D'où vient le crédit auto ?"}).json()
    assert answer["warnings"] == [] and answer["citations"] == [{"id": "DOC-B-REL", "valid": True}]
    assert "<revue>" in seen["messages"][1]["content"]


def test_off_topic_questions_get_the_fixed_refusal(api, monkeypatch):
    from review.assistant import REFUSAL

    monkeypatch.setattr(app_module, "assistant_model", lambda: (lambda messages: REFUSAL, "fake"))
    answer = api.post("/api/ask", json={"case_id": "CR-202", "question": "Une recette de pâtes bolognaise ?"}).json()
    assert answer["off_topic"] is True and answer["answer"] == REFUSAL and answer["warnings"] == []


def test_system_prompt_scopes_the_assistant(api, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        app_module, "assistant_model", lambda: (lambda m: seen.setdefault("m", m) and "ok [CR-202]", "fake")
    )
    api.post("/api/ask", json={"case_id": "CR-202", "question": "Résumé ?"})
    prompt = seen["m"][0]["content"]
    assert "recette" in prompt and "autre client" in prompt and "{refusal}" not in prompt

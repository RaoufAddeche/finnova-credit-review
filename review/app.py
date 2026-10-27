"""Agent workstation: JSON endpoints, the console and the printable note.

Run: uvicorn review.app:app --port 8001   (the FinNova API must run on :8000)
"""

import base64
import json
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from httpx import HTTPStatusError
from pydantic import BaseModel, ValidationError

from review import assistant, note
from review.client import FinNovaClient
from review.config import CASE_IDS, DOCUMENTS_DIR, ROOT
from review.extraction import get_provider
from review.models import Review
from review.pipeline import portfolio_ibans, review_case, run_review
from review.store import DECISIONS, RULES_VERSION, Store, action_key, digest, now

app = FastAPI(title="FinNova · Credit Case Review Assistant")
STATIC = ROOT / "review" / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")

MAX_FILES = 10
MAX_PDF_BYTES = 5 * 1024 * 1024
SAFE_NAME = re.compile(r"^[\w.\- ]{1,120}\.pdf$", re.IGNORECASE)


@lru_cache
def provider():
    # Built once: the hybrid provider hashes the reference PDFs at start-up.
    return get_provider()


@lru_cache
def store() -> Store:
    return Store()


@lru_cache
def assistant_model():
    """None without a key: the console then hides the assistant instead of failing."""
    return assistant.openai_model() if os.getenv("OPENAI_API_KEY") else None


def actor(request: Request) -> str:
    """Who is acting, for the audit trail.

    Caddy authenticates every request and forwards the Authorization header.
    No port is published on the host, so nothing but Caddy can reach the app
    and the header can be trusted. Locally there is no auth: "local".
    """
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            return base64.b64decode(header[6:]).decode().split(":", 1)[0] or "local"
        except ValueError:
            pass
    return "local"


@app.get("/api/cases")
def cases() -> list[str]:
    return CASE_IDS


@app.get("/api/me")
def me(request: Request) -> dict:
    return {
        "user": actor(request),
        "rules_version": RULES_VERSION,
        "decisions": DECISIONS,
        "assistant": assistant_model()[1] if assistant_model() else None,
    }


@app.get("/api/queue")
def queue() -> list[dict]:
    """The review queue: one line per case, enough to choose what to open first."""
    rows = []
    for case_id in CASE_IDS:
        r = review(case_id)
        decisions = store().decisions(case_id)
        done = store().action_states(case_id)
        rows.append(
            {
                "case_id": case_id,
                "applicants": [i.name for i in r.incomes],
                "budget_status": r.budget_status,
                "meets_rule": r.scenarios[0].meets_rule,
                "remaining_living_eur": r.scenarios[0].remaining_living_eur,
                "threshold_eur": r.scenarios[0].threshold_eur,
                "critical": sum(f.severity == "critical" for f in r.findings),
                "open_actions": sum(not done.get(action_key(a.text), {}).get("done") for a in r.actions),
                "decision": decisions[0] if decisions else None,
                "stale_decision": bool(decisions) and decisions[0]["review_digest"] != digest(r.model_dump_json()),
            }
        )
    return rows


@app.get("/api/reviews/{case_id}", response_model=Review)
def review(case_id: str):
    try:
        return review_case(case_id, provider=provider())
    except HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=f"FinNova API: {case_id}") from exc


@app.get("/api/reviews/{case_id}/agent-format")
def agent_format(case_id: str) -> dict:
    return review(case_id).to_agent_format()


@app.get("/api/cases/{case_id}/raw")
def raw_case(case_id: str) -> dict:
    """The two API payloads of a case, as a template for the sandbox."""
    client = FinNovaClient()
    try:
        return {"case": client.case(case_id), "income_assignments": client.income_assignments(case_id)}
    except HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=case_id) from exc


@app.post("/api/reviews", response_model=Review)
async def review_custom(
    case: str = Form(..., description="Same shape as GET /api/v1/cases/{id}"),
    income_assignments: str = Form(..., description="Same shape as GET /api/v1/cases/{id}/income-assignments"),
    files: list[UploadFile] = File(default=[]),
):
    """Review a case that is not in the FinNova API: pasted JSON plus uploaded PDFs.

    A PDF listed in the manifest but not uploaded falls back to the bundled
    document of the same name, so editing only the JSON is enough for a
    what-if (change a rent, add a commitment...).
    """
    try:
        case_data, rows = json.loads(case), json.loads(income_assignments)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=f"JSON invalide : {exc}") from exc
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=413, detail=f"{MAX_FILES} PDF au maximum")

    with tempfile.TemporaryDirectory() as tmp:
        paths: dict[str, Path] = {}
        for upload in files:
            name = Path(upload.filename or "").name
            body = await upload.read(MAX_PDF_BYTES + 1)
            if not SAFE_NAME.match(name):
                raise HTTPException(status_code=422, detail=f"Nom de fichier refusé : {name!r}")
            if len(body) > MAX_PDF_BYTES or not body.startswith(b"%PDF"):
                raise HTTPException(status_code=422, detail=f"{name} : PDF de 5 Mo maximum attendu")
            paths[name] = Path(tmp) / name
            paths[name].write_bytes(body)
        try:
            for entry in case_data["documents"]:
                bundled = DOCUMENTS_DIR / Path(entry["filename"]).name
                if entry["filename"] not in paths and bundled.exists():
                    paths[entry["filename"]] = bundled
            return run_review(case_data, rows, paths, provider(), portfolio_ibans(FinNovaClient(), case_data))
        except (KeyError, TypeError, StopIteration, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"Dossier incomplet ou mal formé : {exc!r}") from exc


@app.get("/api/cases/{case_id}/workspace")
def workspace(case_id: str) -> dict:
    """What humans did on this case: decisions, ticked actions, audit trail."""
    return {
        "decisions": store().decisions(case_id),
        "actions": store().action_states(case_id),
        "audit": store().audit(case_id),
        # The console matches ticked actions by key; it cannot hash like the server.
        "keys": {a.text: action_key(a.text) for a in review(case_id).actions},
    }


class DecisionIn(BaseModel):
    decision: str
    reason: str


@app.post("/api/cases/{case_id}/decision")
def decide(case_id: str, body: DecisionIn, request: Request) -> dict:
    current = review(case_id)
    try:
        return store().record_decision(case_id, body.decision, body.reason, actor(request), current.model_dump_json())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ActionIn(BaseModel):
    text: str
    done: bool


@app.put("/api/cases/{case_id}/actions")
def tick(case_id: str, body: ActionIn, request: Request) -> dict:
    if body.text not in {a.text for a in review(case_id).actions}:
        raise HTTPException(status_code=404, detail="Action inconnue pour ce dossier")
    store().set_action(case_id, action_key(body.text), body.text, body.done, actor(request))
    return {"key": action_key(body.text), "done": body.done}


class Question(BaseModel):
    question: str
    history: list[dict] = []
    case_id: str | None = None
    review: Review | None = None  # a sandbox result, which has no case id to recompute


@app.post("/api/ask", response_model=assistant.Answer)
def ask(body: Question, request: Request):
    model = assistant_model()
    if model is None:
        raise HTTPException(status_code=503, detail="Assistant indisponible : aucune clé de modèle configurée")
    if not body.question.strip() or len(body.question) > 1000:
        raise HTTPException(status_code=422, detail="Question vide ou trop longue (1 000 caractères au plus)")
    if body.case_id:
        subject = review(body.case_id)
        store().log(body.case_id, actor(request), "question", body.question.strip())
    elif body.review:
        subject = body.review
    else:
        raise HTTPException(status_code=422, detail="case_id ou review requis")
    return assistant.ask(subject, body.question.strip(), body.history, *model)


@app.get("/note/{case_id}", response_class=HTMLResponse)
def review_note(case_id: str, request: Request):
    store().log(case_id, actor(request), "note_exported", "Note de revue générée")
    return note.render(
        review(case_id), store().decisions(case_id), store().action_states(case_id), actor(request), now()
    )


@app.get("/documents/{filename}")
def document(filename: str):
    path = (DOCUMENTS_DIR / filename).resolve()
    if path.parent != DOCUMENTS_DIR.resolve() or not path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="application/pdf")


@app.get("/samples/{case_id}/{name}")
def sample(case_id: str, name: str):
    """Ready-made new case (JSON + PDFs) to try the sandbox with."""
    folder = (ROOT / "samples").resolve()
    path = (folder / case_id / name).resolve()
    if path.parent.parent != folder or not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(path)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")

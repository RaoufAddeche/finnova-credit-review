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


CASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,39}$")


def queue_ids() -> list[str]:
    return CASE_IDS + [c["case_id"] for c in store().added_cases()]


@app.get("/api/queue")
def queue() -> list[dict]:
    """The review queue: one line per case, enough to choose what to open first."""
    added = {c["case_id"]: c for c in store().added_cases()}
    rows = []
    for case_id in queue_ids():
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
                "added_by": added[case_id]["added_by"] if case_id in added else None,
                "added_at": added[case_id]["added_at"] if case_id in added else None,
            }
        )
    return rows


def with_bundled(case: dict, paths: dict[str, Path]) -> dict[str, Path]:
    """A listed PDF that was not supplied falls back to the bundled one of the same name."""
    paths = dict(paths)
    for entry in case["documents"]:
        bundled = DOCUMENTS_DIR / Path(entry["filename"]).name
        if entry["filename"] not in paths and bundled.exists():
            paths[entry["filename"]] = bundled
    return paths


def iban_owners(case: dict) -> dict[str, str]:
    owners = portfolio_ibans(FinNovaClient(), case)
    for added in store().added_cases():
        if added["case_id"] != case["case_id"]:
            other, _ = store().added_case(added["case_id"])
            for a in other["applicants"]:
                owners.setdefault(a["primary_iban"], f"{a['name']} ({added['case_id']})")
    return owners


@app.get("/api/reviews/{case_id}", response_model=Review)
def review(case_id: str):
    if case_id not in CASE_IDS and (stored := store().added_case(case_id)):
        case, rows = stored
        folder = store().uploads(case_id)
        paths = {p.name: p for p in folder.glob("*.pdf")} if folder.exists() else {}
        return run_review(case, rows, with_bundled(case, paths), provider(), iban_owners(case))
    try:
        return review_case(case_id, provider=provider())
    except HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=f"Dossier inconnu : {case_id}") from exc


@app.get("/api/reviews/{case_id}/agent-format")
def agent_format(case_id: str) -> dict:
    return review(case_id).to_agent_format()


@app.get("/api/cases/{case_id}/raw")
def raw_case(case_id: str) -> dict:
    """The two API payloads of a case, as a template for the sandbox."""
    if stored := store().added_case(case_id):
        return {"case": stored[0], "income_assignments": stored[1]}
    client = FinNovaClient()
    try:
        return {"case": client.case(case_id), "income_assignments": client.income_assignments(case_id)}
    except HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=case_id) from exc


async def read_uploads(files: list[UploadFile]) -> dict[str, bytes]:
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=413, detail=f"{MAX_FILES} PDF au maximum")
    bodies = {}
    for upload in files:
        name = Path(upload.filename or "").name
        body = await upload.read(MAX_PDF_BYTES + 1)
        if not SAFE_NAME.match(name):
            raise HTTPException(status_code=422, detail=f"Nom de fichier refusé : {name!r}")
        if len(body) > MAX_PDF_BYTES or not body.startswith(b"%PDF"):
            raise HTTPException(status_code=422, detail=f"{name} : PDF de 5 Mo maximum attendu")
        bodies[name] = body
    return bodies


def parse_payloads(case: str, income_assignments: str) -> tuple[dict, list[dict]]:
    try:
        return json.loads(case), json.loads(income_assignments)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=f"JSON invalide : {exc}") from exc


def review_payloads(case: dict, rows: list[dict], bodies: dict[str, bytes]) -> Review:
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for name, body in bodies.items():
            paths[name] = Path(tmp) / name
            paths[name].write_bytes(body)
        try:
            return run_review(case, rows, with_bundled(case, paths), provider(), iban_owners(case))
        except (KeyError, TypeError, StopIteration, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"Dossier incomplet ou mal formé : {exc!r}") from exc


@app.post("/api/reviews", response_model=Review)
async def review_custom(
    case: str = Form(..., description="Same shape as GET /api/v1/cases/{id}"),
    income_assignments: str = Form(..., description="Same shape as GET /api/v1/cases/{id}/income-assignments"),
    files: list[UploadFile] = File(default=[]),
):
    """Review a case that is not in the FinNova API, without keeping it: a simulation.

    A PDF listed in the manifest but not uploaded falls back to the bundled
    document of the same name, so editing only the JSON is enough for a
    what-if (change a rent, add a commitment...).
    """
    case_data, rows = parse_payloads(case, income_assignments)
    return review_payloads(case_data, rows, await read_uploads(files))


@app.post("/api/cases", status_code=201)
async def add_case(
    request: Request,
    case: str = Form(...),
    income_assignments: str = Form(...),
    files: list[UploadFile] = File(default=[]),
) -> dict:
    """Put a case in the review queue, for every agent, with its PDFs."""
    case_data, rows = parse_payloads(case, income_assignments)
    case_id = str(case_data.get("case_id", ""))
    if not CASE_ID.match(case_id):
        raise HTTPException(status_code=422, detail="Référence invalide : lettres, chiffres, - et _ (40 au plus)")
    if case_id in queue_ids():
        raise HTTPException(
            status_code=409, detail=f"Le dossier {case_id} est déjà dans la file : changez la référence"
        )
    bodies = await read_uploads(files)
    review_payloads(case_data, rows, bodies)  # refuse a case the pipeline cannot review
    store().add_case(case_data, rows, bodies, actor(request))
    return {"case_id": case_id}


@app.delete("/api/cases/{case_id}")
def remove_case(case_id: str, request: Request) -> dict:
    if case_id in CASE_IDS:
        raise HTTPException(status_code=403, detail="Les dossiers de l'API FinNova ne se retirent pas de la file")
    if not store().added_case(case_id):
        raise HTTPException(status_code=404, detail=f"Dossier inconnu : {case_id}")
    store().remove_case(case_id, actor(request))
    return {"removed": case_id}


@app.get("/api/cases/{case_id}/documents/{filename}")
def case_document(case_id: str, filename: str):
    """A case's PDF: its own upload first, else the bundled document of that name."""
    for folder in (store().uploads(case_id), DOCUMENTS_DIR):
        path = (folder / filename).resolve()
        if path.parent == folder.resolve() and path.is_file():
            return FileResponse(path, media_type="application/pdf")
    raise HTTPException(status_code=404)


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

"""Agent console: JSON endpoints and one static page.

Run: uvicorn review.app:app --port 8001   (the FinNova API must run on :8000)
"""

import json
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from httpx import HTTPStatusError
from pydantic import ValidationError

from review.client import FinNovaClient
from review.config import CASE_IDS, DOCUMENTS_DIR, ROOT
from review.extraction import get_provider
from review.models import Review
from review.pipeline import portfolio_ibans, review_case, run_review

app = FastAPI(title="FinNova · Credit Case Review Assistant")
STATIC = ROOT / "review" / "static"

MAX_FILES = 10
MAX_PDF_BYTES = 5 * 1024 * 1024
SAFE_NAME = re.compile(r"^[\w.\- ]{1,120}\.pdf$", re.IGNORECASE)


@lru_cache
def provider():
    # Built once: the hybrid provider hashes the reference PDFs at start-up.
    return get_provider()


@app.get("/api/cases")
def cases() -> list[str]:
    return CASE_IDS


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

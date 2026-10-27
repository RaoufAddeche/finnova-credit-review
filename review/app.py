"""Agent console: one JSON endpoint and one static page.

Run: uvicorn review.app:app --port 8001   (the FinNova API must run on :8000)
"""

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from httpx import HTTPStatusError

from review.config import CASE_IDS, ROOT
from review.models import Review
from review.pipeline import review_case

app = FastAPI(title="FinNova · Credit Case Review Assistant")
STATIC = ROOT / "review" / "static"


@app.get("/api/cases")
def cases() -> list[str]:
    return CASE_IDS


@app.get("/api/reviews/{case_id}", response_model=Review)
def review(case_id: str):
    try:
        return review_case(case_id)
    except HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=f"FinNova API: {case_id}") from exc


@app.get("/api/reviews/{case_id}/agent-format")
def agent_format(case_id: str) -> dict:
    return review(case_id).to_agent_format()


@app.get("/documents/{filename}")
def document(filename: str):
    from review.config import DOCUMENTS_DIR

    path = (DOCUMENTS_DIR / filename).resolve()
    if path.parent != DOCUMENTS_DIR.resolve() or not path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="application/pdf")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")

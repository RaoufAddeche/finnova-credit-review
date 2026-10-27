"""Runtime configuration, read once from the environment."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The FinNova API (case/api) runs separately: `uvicorn api.server:app` from case/.
FINNOVA_API_URL = os.getenv("FINNOVA_API_URL", "http://127.0.0.1:8000")

# The API exposes no "list cases" endpoint, so the portfolio we cross-check
# against (IBAN reuse between files, for instance) is configured explicitly.
CASE_IDS = [c.strip() for c in os.getenv("FINNOVA_CASE_IDS", "CR-101,CR-202").split(",") if c.strip()]

DOCUMENTS_DIR = Path(os.getenv("FINNOVA_DOCUMENTS_DIR", ROOT / "case" / "documents"))

# "mock" replays extractions keyed by hand from the PDFs (offline, free,
# deterministic). "claude" reads the PDFs with Claude vision.
EXTRACTION_PROVIDER = os.getenv("EXTRACTION_PROVIDER", "mock")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")

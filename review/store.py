"""What the agent does with a review: decisions, ticked actions, audit trail,
and the cases agents added to the queue themselves.

The review itself is never stored — it is recomputed from the sources, so it
always reflects the current data and rules. What is stored is what a human
did, and the exact review they did it on: every decision keeps the rules
version and a digest of the review, so an auditor can tell whether the
agent decided on the same facts the tool shows today.

SQLite: one file, no server, enough for a review team's volume.
"""

import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from review.config import ROOT

DB_PATH = Path(os.getenv("FINNOVA_DB", ROOT / ".data" / "review.db"))

# Bumped whenever a check, a threshold or the income method changes.
RULES_VERSION = "1.2.0"

DECISIONS = {
    "continue": "Poursuivre la revue",
    "documents_requested": "Pièces complémentaires demandées",
    "escalated": "Escalade (contrôle documentaire / risque)",
    "correction": "Correction du dossier demandée",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    review_digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS action_states (
    case_id TEXT NOT NULL,
    action_key TEXT NOT NULL,
    done INTEGER NOT NULL,
    actor TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (case_id, action_key)
);
CREATE TABLE IF NOT EXISTS added_cases (
    case_id TEXT PRIMARY KEY,
    case_json TEXT NOT NULL,
    assignments_json TEXT NOT NULL,
    added_by TEXT NOT NULL,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    event TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def digest(review_json: str) -> str:
    """Fingerprint of the facts a decision was taken on (the date of the run excluded)."""
    data = json.loads(review_json)
    data.pop("as_of", None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


def action_key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class Store:
    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        finally:
            db.close()

    def _audit(self, db, case_id: str, actor: str, event: str, detail: str) -> None:
        db.execute(
            "INSERT INTO audit (case_id, at, actor, event, detail) VALUES (?, ?, ?, ?, ?)",
            (case_id, now(), actor, event, detail),
        )

    def record_view(self, case_id: str, actor: str) -> None:
        with self._db() as db:
            self._audit(db, case_id, actor, "review_viewed", f"Revue consultée (règles {RULES_VERSION})")

    def record_decision(self, case_id: str, decision: str, reason: str, actor: str, review_json: str) -> dict:
        if decision not in DECISIONS:
            raise ValueError(f"Décision inconnue : {decision}")
        reason = reason.strip()
        if len(reason) < 10:
            raise ValueError("Le motif est obligatoire (10 caractères au moins).")
        row = {
            "case_id": case_id,
            "decision": decision,
            "reason": reason,
            "actor": actor,
            "created_at": now(),
            "rules_version": RULES_VERSION,
            "review_digest": digest(review_json),
        }
        with self._db() as db:
            db.execute(
                "INSERT INTO decisions (case_id, decision, reason, actor, created_at, rules_version, review_digest) "
                "VALUES (:case_id, :decision, :reason, :actor, :created_at, :rules_version, :review_digest)",
                row,
            )
            self._audit(db, case_id, actor, "decision", f"{DECISIONS[decision]} — {reason}")
        return row

    def decisions(self, case_id: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM decisions WHERE case_id = ? ORDER BY id DESC", (case_id,)).fetchall()
        return [dict(r) for r in rows]

    def set_action(self, case_id: str, key: str, text: str, done: bool, actor: str) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO action_states VALUES (?, ?, ?, ?, ?) ON CONFLICT (case_id, action_key) "
                "DO UPDATE SET done = excluded.done, actor = excluded.actor, updated_at = excluded.updated_at",
                (case_id, key, int(done), actor, now()),
            )
            self._audit(db, case_id, actor, "action_done" if done else "action_reopened", text)

    def action_states(self, case_id: str) -> dict[str, dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM action_states WHERE case_id = ?", (case_id,)).fetchall()
        return {
            r["action_key"]: {"done": bool(r["done"]), "actor": r["actor"], "updated_at": r["updated_at"]} for r in rows
        }

    def audit(self, case_id: str, limit: int = 200) -> list[dict]:
        with self._db() as db:
            rows = db.execute(
                "SELECT at, actor, event, detail FROM audit WHERE case_id = ? ORDER BY id DESC LIMIT ?",
                (case_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Cases added from the console --------------------------------------
    # Their PDFs live next to the database, one folder per case.

    def uploads(self, case_id: str) -> Path:
        return self.path.parent / "uploads" / case_id

    def add_case(self, case: dict, assignments: list[dict], files: dict[str, bytes], actor: str) -> None:
        case_id = case["case_id"]
        folder = self.uploads(case_id)
        folder.mkdir(parents=True, exist_ok=True)
        for name, body in files.items():
            (folder / name).write_bytes(body)
        with self._db() as db:
            db.execute(
                "INSERT INTO added_cases VALUES (?, ?, ?, ?, ?)",
                (case_id, json.dumps(case), json.dumps(assignments), actor, now()),
            )
            self._audit(db, case_id, actor, "case_added", f"Dossier ajouté à la file avec {len(files)} PDF")

    def added_cases(self) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT case_id, added_by, added_at FROM added_cases ORDER BY added_at").fetchall()
        return [dict(r) for r in rows]

    def added_case(self, case_id: str) -> tuple[dict, list[dict]] | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM added_cases WHERE case_id = ?", (case_id,)).fetchone()
        return (json.loads(row["case_json"]), json.loads(row["assignments_json"])) if row else None

    def remove_case(self, case_id: str, actor: str) -> None:
        """The case leaves the queue; its decisions and audit trail stay, as an audit trail must."""
        with self._db() as db:
            db.execute("DELETE FROM added_cases WHERE case_id = ?", (case_id,))
            self._audit(db, case_id, actor, "case_removed", "Dossier retiré de la file")
        shutil.rmtree(self.uploads(case_id), ignore_errors=True)

    def log(self, case_id: str, actor: str, event: str, detail: str) -> None:
        with self._db() as db:
            self._audit(db, case_id, actor, event, detail)

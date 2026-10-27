"""Builds samples/CR-303: a new, clean case to try the sandbox with.

Everything is consistent on purpose (valid IBAN, documents matching the
flows, a known commitment on the statement), so the expected review is a
stable verdict with no critical point: the tool must not flag a sound file.

    .venv/bin/python scripts/make_sample.py
"""

import json
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

OUT = Path(__file__).resolve().parents[1] / "samples" / "CR-303"
NAVY, INK, MUTED, LINE = HexColor("#14365A"), HexColor("#14365A"), HexColor("#3D4A5C"), HexColor("#B8C4D6")
IBAN = "BE46063123456789"


def document(filename: str, issuer: str, title: str, rows: list[tuple[str, str]]) -> None:
    width, height = A4
    c = Canvas(str(OUT / filename), pagesize=A4)
    c.setFillColor(HexColor("#F7F7F7"))
    c.rect(0, 0, width, height, stroke=0, fill=1)
    c.setFillColor(NAVY)
    c.rect(30, height - 85, width - 60, 52, stroke=0, fill=1)
    c.setFillColor(HexColor("#FFFFFF"))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(44, height - 66, issuer)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(44, height - 125, title)
    c.setStrokeColor(LINE)
    c.line(44, height - 140, width - 44, height - 140)
    y = height - 170
    for label, value in rows:
        if label == "---":
            c.line(44, y + 8, width - 44, y + 8)
            y -= 18
            continue
        c.setFont("Helvetica", 10)
        c.setFillColor(MUTED)
        c.drawString(46, y, label)
        c.setFont("Helvetica-Bold", 11)
        c.setFillColor(INK)
        c.drawString(322, y, value)
        y -= 36
    c.setFont("Helvetica", 9)
    c.setFillColor(MUTED)
    c.line(46, 92, width - 46, 92)
    c.drawString(46, 72, "Document fictif - exemple généré pour la démonstration")
    c.save()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for month, label in (("08", "août"), ("09", "septembre")):
        last = "31" if month == "08" else "30"
        document(
            f"CR-303_bulletin_{month}.pdf",
            "BRASSERIE DU PORT SRL",
            f"Bulletin de rémunération | {label} 2026",
            [
                ("Salariée", "Julie Lambert"),
                ("Période", f"01/{month}/2026 - {last}/{month}/2026"),
                ("Salaire net récurrent", "2 900,00 EUR"),
                ("Prime ponctuelle", "0,00 EUR"),
                ("---", ""),
                ("Net à verser", "2 900,00 EUR"),
                ("Employeur", "Brasserie du Port SRL"),
            ],
        )
    document(
        "CR-303_releve_bancaire.pdf",
        "BANQUE RIVAGE",
        "Relevé de compte | septembre 2026",
        [
            ("Titulaire", "Julie Lambert"),
            ("Compte", "BE46 0631 2345 6789"),
            ("Période", "01/09/2026 - 30/09/2026"),
            ("Salaire Brasserie du Port 09", "+2 900,00 EUR"),
            ("Loyer 05/09", "-750,00 EUR"),
            ("Crédit consommation 10/09", "-150,00 EUR"),
            ("Référence du relevé", "BR-SEP26-4410"),
        ],
    )

    documents = [
        {"id": "DOC-C-08", "filename": "CR-303_bulletin_08.pdf", "type": "payslip", "applicant_id": "AP-303"},
        {"id": "DOC-C-09", "filename": "CR-303_bulletin_09.pdf", "type": "payslip", "applicant_id": "AP-303"},
        {
            "id": "DOC-C-REL",
            "filename": "CR-303_releve_bancaire.pdf",
            "type": "bank_statement",
            "applicant_id": "AP-303",
        },
    ]
    case = {
        "case_id": "CR-303",
        "status": "manual_review",
        "created_at": "2026-10-20",
        "purpose": "Travaux de cuisine",
        "loan": {"amount_eur": 9000, "term_months": 36, "monthly_instalment_eur": 270},
        "applicants": [
            {
                "id": "AP-303",
                "role": "primary",
                "name": "Julie Lambert",
                "declared_net_monthly_income_eur": 2900,
                "declared_employer": "Brasserie du Port SRL",
                "primary_iban": IBAN,
            }
        ],
        "employments": [
            {
                "applicant_id": "AP-303",
                "employer_name": "Brasserie du Port SRL",
                "known_salary_payers": ["Brasserie du Port SRL"],
                "employment_type": "permanent",
                "declared_start_date": "2021-03-01",
                "information_source": "applicant_declaration",
                "last_updated_at": "2026-10-20",
            }
        ],
        "budget": {
            "calculated_at": "2026-10-21",
            "income_eur": 2900,
            "housing_eur": 750,
            "household_essential_eur": 400,
            "existing_credit_instalments_eur": 150,
            "new_credit_instalment_eur": 270,
            "remaining_living_eur": 1330,
            "threshold_eur": 1000,
            "meets_budget_rule": True,
            "source": "declarations_and_previous_snapshot",
        },
        "commitments": {
            "as_of": "2026-10-21",
            "items": [
                {
                    "id": "COM-C1",
                    "applicant_id": "AP-303",
                    "type": "consumer_credit",
                    "monthly_instalment_eur": 150,
                    "status": "active",
                    "started_at": "2025-03-01",
                }
            ],
        },
        "notes": [],
        "documents": documents,
    }
    assignments = [
        {
            "assignment_id": f"AS-TX-C-{m}",
            "applicant_id": "AP-303",
            "month": f"2026-{m}",
            "amount_eur": 2900,
            "currency": "EUR",
            "payment_reference": f"TX-C-{m}",
            "payment_label": f"BRASSERIE DU PORT SALAIRE {m}",
            "payer_name": "Brasserie du Port SRL",
            "credited_account_iban": IBAN,
            "income_type_candidate": "salary",
            "confidence": 0.96,
            "signals": {
                "matches_declared_employer": True,
                "credited_to_primary_account": True,
                "salary_like_label": True,
            },
        }
        for m in ("07", "08", "09")
    ]
    (OUT / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "income_assignments.json").write_text(
        json.dumps(assignments, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()

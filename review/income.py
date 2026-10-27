"""Income reconciliation: which assignments count, and why.

The rules give no single method, only the duty to say what was retained,
excluded or left uncertain. The method here:

1. An assignment whose payer is not a known salary payer of the applicant,
   with no employer signal, is **excluded** — whatever its category says.
2. A payment whose label says bonus / one-off is **one-off**: real money,
   but not a monthly income. A high confidence score does not change that,
   because confidence measures attribution, not recurrence.
3. Everything else is **recurring**, summed per month (salaries can arrive
   in several transfers: PART1 + SOLDE).
4. The retained income is the *lowest* recurring month of the window — the
   prudent reading — and the spread between months is reported.
"""

import re
from collections import defaultdict

from review.models import ApplicantIncome, IncomeLine

ONE_OFF_LABEL = re.compile(r"PRIME|BONUS|EXCEPTIONNEL|GRATIFICATION|13E", re.IGNORECASE)
MIN_CONFIDENCE = 0.5


def classify(row: dict, known_payers: list[str]) -> tuple[str, str]:
    signals = row["signals"]
    if row["payer_name"] not in known_payers and not signals["matches_declared_employer"]:
        return "excluded", f"Payeur « {row['payer_name']} » inconnu de l'employeur déclaré"
    if row["confidence"] < MIN_CONFIDENCE:
        return "excluded", f"Score d'attribution {row['confidence']:.2f} sous le seuil de {MIN_CONFIDENCE}"
    if ONE_OFF_LABEL.search(row["payment_label"]):
        return "one_off", "Libellé de prime ponctuelle : non récurrent malgré le score"
    if row["payer_name"] != known_payers[0]:
        return "recurring", f"Alias de paie connu ({row['payer_name']})"
    return "recurring", "Salaire de l'employeur déclaré"


def reconcile(applicant: dict, employment: dict, rows: list[dict]) -> ApplicantIncome:
    known = employment["known_salary_payers"]
    lines, monthly = [], defaultdict(float)
    for row in sorted(rows, key=lambda r: (r["month"], r["assignment_id"])):
        treatment, reason = classify(row, known)
        lines.append(
            IncomeLine(
                assignment_id=row["assignment_id"],
                month=row["month"],
                amount_eur=row["amount_eur"],
                label=row["payment_label"],
                payer=row["payer_name"],
                confidence=row["confidence"],
                treatment=treatment,
                reason=reason,
            )
        )
        if treatment == "recurring":
            monthly[row["month"]] += row["amount_eur"]
    return ApplicantIncome(
        applicant_id=applicant["id"],
        name=applicant["name"],
        declared_eur=applicant["declared_net_monthly_income_eur"],
        retained_eur=min(monthly.values()) if monthly else None,
        monthly_recurring=dict(sorted(monthly.items())),
        lines=lines,
    )

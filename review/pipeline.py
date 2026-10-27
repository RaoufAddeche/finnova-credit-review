"""One entry point: ``review_case(case_id) -> Review``.

collect (API) -> extract (documents) -> reconcile (income) -> check
-> budget scenarios -> actions & summary

The only non-deterministic step is extraction, and it only transcribes.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from review import budget
from review.checks import CHECKS, Doc, ReviewContext, euros
from review.client import FinNovaClient
from review.config import CASE_IDS, DOCUMENTS_DIR
from review.extraction import ExtractionProvider, get_provider
from review.forensics import fingerprint
from review.income import reconcile
from review.models import Action, DocumentCheck, Finding, Review, Scenario

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
KIND_ORDER = {"contradiction": 0, "hypothesis": 1, "fact": 2}


def review_case(
    case_id: str, client: FinNovaClient | None = None, provider: ExtractionProvider | None = None
) -> Review:
    """Review a case served by the FinNova API, its PDFs read from DOCUMENTS_DIR."""
    client = client or FinNovaClient()
    case = client.case(case_id)
    assignments = client.income_assignments(case_id)
    paths = {d["filename"]: DOCUMENTS_DIR / d["filename"] for d in case["documents"]}
    return run_review(case, assignments, paths, provider or get_provider(), portfolio_ibans(client, case))


def portfolio_ibans(client: FinNovaClient, case: dict) -> dict[str, str]:
    """IBAN -> owner, for every applicant of the configured portfolio plus this case."""
    owners = {}
    for other_id in CASE_IDS:
        if other_id == case["case_id"]:
            continue
        for a in client.case(other_id)["applicants"]:
            owners[a["primary_iban"]] = f"{a['name']} ({other_id})"
    for a in case["applicants"]:
        owners[a["primary_iban"]] = f"{a['name']} ({case['case_id']})"
    return owners


def run_review(
    case: dict,
    assignments: list[dict],
    paths: dict[str, Path],
    provider: ExtractionProvider,
    iban_owners: dict[str, str],
) -> Review:
    """The pipeline proper. Knows nothing about where the case and its PDFs came from."""
    case_id = case["case_id"]

    # 2. Extract (1. Collect is the caller's job)
    supplied = [(e, paths[e["filename"]]) for e in case["documents"] if paths.get(e["filename"], Path()).is_file()]
    missing = [e for e in case["documents"] if e not in [s for s, _ in supplied]]

    def extract(path: Path):
        try:
            return provider.extract(path)
        except Exception:  # an unreadable document goes to a human, it never stops the review
            return None

    # Documents are independent: a live model reads them concurrently.
    with ThreadPoolExecutor(max_workers=8) as pool:
        extracted = list(pool.map(extract, [p for _, p in supplied]))
    docs = [Doc(entry=e, data=data, print_=fingerprint(p)) for (e, p), data in zip(supplied, extracted, strict=True)]

    # 3. Reconcile income
    incomes = {}
    for applicant in case["applicants"]:
        employment = next(e for e in case["employments"] if e["applicant_id"] == applicant["id"])
        rows = [r for r in assignments if r["applicant_id"] == applicant["id"]]
        incomes[applicant["id"]] = reconcile(applicant, employment, rows)

    # 4. Check
    ctx = ReviewContext(case=case, incomes=incomes, docs=docs, iban_owners=iban_owners)
    findings = [f for check in CHECKS for f in check(ctx)]
    findings += _unusable_documents(missing, docs)
    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], KIND_ORDER[f.kind]))

    # 5. Budget scenarios
    historical, scenarios = _scenarios(ctx)
    if any(i.retained_eur is None for i in incomes.values()):
        status = "unresolved"
    elif len({s.meets_rule for s in scenarios}) == 1:
        status = "confirmed"
    else:
        status = "conditional"

    # 6. Actions & summary
    actions = _actions(findings, scenarios, status)
    return Review(
        case_id=case_id,
        as_of=date.today().isoformat(),
        summary=_summary(case, historical, scenarios, status, findings),
        budget_status=status,
        historical=historical,
        scenarios=scenarios,
        incomes=list(incomes.values()),
        documents=[
            DocumentCheck(
                document_id=d.entry["id"],
                filename=d.entry["filename"],
                doc_type=d.entry["type"],
                reliability="unreadable"
                if d.data is None
                else "inconsistent"
                if d.entry["id"] in ctx.flagged
                else "consistent",
                extracted=d.data.model_dump(exclude_none=True) if d.data else {},
                technical_signals=[],
            )
            for d in docs
        ],
        findings=findings,
        actions=actions,
        extraction_provider=provider.name,
    )


def _unusable_documents(missing: list[dict], docs: list[Doc]) -> list[Finding]:
    findings = [
        Finding(
            kind="fact",
            severity="warning",
            title=f"Pièce absente : {entry['filename']}",
            detail="Listée dans le manifeste du dossier mais non fournie ; aucun contrôle n'a pu porter dessus.",
            sources=[entry["id"]],
            action=Action(type="request_document", text=f"Obtenir la pièce {entry['id']}"),
        )
        for entry in missing
    ]
    findings += [
        Finding(
            kind="fact",
            severity="warning",
            title=f"Pièce non lue : {d.entry['filename']}",
            detail="L'extraction a échoué ou a été refusée ; la pièce est laissée à la lecture humaine.",
            sources=[d.ref],
            action=Action(type="verify", text=f"Lire {d.entry['id']} manuellement"),
        )
        for d in docs
        if d.data is None
    ]
    return findings


def _scenarios(ctx: ReviewContext) -> tuple[Scenario, list[Scenario]]:
    case, b, loan = ctx.case, ctx.case["budget"], ctx.case["loan"]
    threshold = budget.threshold(len(case["applicants"]), loan["amount_eur"], loan["term_months"])
    common = dict(
        essentials=b["household_essential_eur"], new_instalment=loan["monthly_instalment_eur"], threshold_eur=threshold
    )

    historical = budget.scenario(
        "historical",
        f"Budget historique ({b['calculated_at']})",
        income=b["income_eur"],
        housing=b["housing_eur"],
        existing_credits=b["existing_credit_instalments_eur"],
        assumptions=["Déclarations et engagements connus à la date du calcul"],
        **common,
    )

    # Reviewed: retained income, rent from a consistent housing notice, active API commitments.
    income = sum(i.retained_eur or 0 for i in ctx.incomes.values())
    housing, housing_note = b["housing_eur"], "Loyer du budget historique"
    for d in ctx.docs:
        if d.entry["type"] == "housing_notice" and d.data and d.data.rent_eur and d.entry["id"] not in ctx.flagged:
            housing, housing_note = d.data.rent_eur, f"Loyer de {d.entry['id']} ({euros(d.data.rent_eur)})"
    credits = sum(c["monthly_instalment_eur"] for c in case["commitments"]["items"] if c["status"] == "active")
    reviewed_assumptions = [
        "Revenus récurrents observés, primes et virements non salariaux exclus: "
        + ", ".join(f"{i.name} {euros(i.retained_eur or 0)}" for i in ctx.incomes.values()),
        housing_note,
        f"Engagements actifs de l'API ({euros(credits)})",
    ]
    reviewed = budget.scenario(
        "reviewed",
        "Budget revu",
        income=income,
        housing=housing,
        existing_credits=credits,
        assumptions=reviewed_assumptions,
        **common,
    )
    scenarios = [reviewed]

    declared = sum(a["declared_net_monthly_income_eur"] for a in case["applicants"])
    if abs(declared - income) >= 1:
        scenarios.append(
            budget.scenario(
                "declared_income",
                "Si les revenus déclarés étaient retenus",
                income=declared,
                housing=housing,
                existing_credits=credits,
                assumptions=["Primes ponctuelles comptées comme revenu mensuel"],
                **common,
            )
        )
    for i, adj in enumerate(ctx.adjustments):
        scenarios.append(
            budget.scenario(
                f"adjustment_{i}",
                f"Si confirmé : {adj.label}",
                income=income + adj.income_delta,
                housing=housing,
                existing_credits=credits + adj.credits_delta,
                assumptions=[f"Chiffre issu de {adj.source}, pièce non fiable en l'état"],
                **common,
            )
        )
    return historical, scenarios


def _actions(findings, scenarios, status) -> list[Action]:
    seen, actions = set(), []
    for f in findings:
        if f.action and f.action.text not in seen:
            seen.add(f.action.text)
            actions.append(f.action)
    reviewed = scenarios[0]
    if status == "confirmed" and not reviewed.meets_rule:
        actions.append(
            Action(
                type="continue",
                text="Critère de reste à vivre non respecté dans tous les scénarios : "
                "décision à l'agent (montant, durée ou revenus complémentaires)",
            )
        )
    elif status == "confirmed":
        actions.append(
            Action(type="continue", text="Critère budgétaire respecté dans tous les scénarios : poursuivre la revue")
        )
    else:
        actions.append(Action(type="continue", text="Suspendre la décision jusqu'aux vérifications ci-dessus"))
    return actions


def _summary(case, historical, scenarios, status, findings) -> str:
    reviewed = scenarios[0]
    verdict = "respecté" if reviewed.meets_rule else "non respecté"
    text = (
        f"Reste à vivre revu {euros(reviewed.remaining_living_eur)} pour un seuil de {euros(reviewed.threshold_eur)} "
        f"(historique {euros(historical.remaining_living_eur)}) : critère {verdict}."
    )
    flips = [s for s in scenarios[1:] if s.meets_rule != reviewed.meets_rule]
    if status == "confirmed":
        text += " Le verdict ne change dans aucun scénario."
    elif flips:
        text += (
            " Il s'inverse si : "
            + " ; ".join(
                f"{s.label.removeprefix('Si confirmé : ').removeprefix('Si ')} ({euros(s.remaining_living_eur)})"
                for s in flips
            )
            + "."
        )
    critical = sum(1 for f in findings if f.severity == "critical")
    if critical:
        text += f" {critical} point(s) critique(s) à lever avant décision."
    return text

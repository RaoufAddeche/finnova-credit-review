"""One entry point: ``review_case(case_id) -> Review``.

collect (API) -> extract (documents) -> reconcile (income) -> check
-> budget scenarios -> actions & summary

The only non-deterministic step is extraction, and it only transcribes.
"""

from datetime import date

from review import budget
from review.checks import CHECKS, Doc, ReviewContext, euros
from review.client import FinNovaClient
from review.config import CASE_IDS, DOCUMENTS_DIR
from review.extraction import ExtractionProvider, get_provider
from review.forensics import fingerprint
from review.income import reconcile
from review.models import Action, DocumentCheck, Review, Scenario

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
KIND_ORDER = {"contradiction": 0, "hypothesis": 1, "fact": 2}


def review_case(case_id: str, client: FinNovaClient | None = None, provider: ExtractionProvider | None = None) -> Review:
    client = client or FinNovaClient()
    provider = provider or get_provider()

    # 1. Collect
    case = client.case(case_id)
    assignments = client.income_assignments(case_id)
    iban_owners = {}
    for other_id in CASE_IDS:
        other = case if other_id == case_id else client.case(other_id)
        for a in other["applicants"]:
            iban_owners[a["primary_iban"]] = f"{a['name']} ({other_id})"

    # 2. Extract
    docs = []
    for entry in case["documents"]:
        path = DOCUMENTS_DIR / entry["filename"]
        try:
            data = provider.extract(path)
        except Exception:  # an unreadable document goes to a human, it never stops the review
            data = None
        docs.append(Doc(entry=entry, data=data, print_=fingerprint(path)))

    # 3. Reconcile income
    incomes = {}
    for applicant in case["applicants"]:
        employment = next(e for e in case["employments"] if e["applicant_id"] == applicant["id"])
        rows = [r for r in assignments if r["applicant_id"] == applicant["id"]]
        incomes[applicant["id"]] = reconcile(applicant, employment, rows)

    # 4. Check
    ctx = ReviewContext(case=case, incomes=incomes, docs=docs, iban_owners=iban_owners)
    findings = [f for check in CHECKS for f in check(ctx)]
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
                document_id=d.entry["id"], filename=d.entry["filename"], doc_type=d.entry["type"],
                reliability="unreadable" if d.data is None else "inconsistent" if d.entry["id"] in ctx.flagged else "consistent",
                extracted=d.data.model_dump(exclude_none=True) if d.data else {},
                technical_signals=[],
            )
            for d in docs
        ],
        findings=findings,
        actions=actions,
        extraction_provider=provider.name,
    )


def _scenarios(ctx: ReviewContext) -> tuple[Scenario, list[Scenario]]:
    case, b, loan = ctx.case, ctx.case["budget"], ctx.case["loan"]
    threshold = budget.threshold(len(case["applicants"]), loan["amount_eur"], loan["term_months"])
    common = dict(essentials=b["household_essential_eur"], new_instalment=loan["monthly_instalment_eur"], threshold_eur=threshold)

    historical = budget.scenario(
        "historical", f"Budget historique ({b['calculated_at']})",
        income=b["income_eur"], housing=b["housing_eur"], existing_credits=b["existing_credit_instalments_eur"],
        assumptions=["Déclarations et engagements connus à la date du calcul"], **common,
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
    reviewed = budget.scenario("reviewed", "Budget revu", income=income, housing=housing,
                               existing_credits=credits, assumptions=reviewed_assumptions, **common)
    scenarios = [reviewed]

    declared = sum(a["declared_net_monthly_income_eur"] for a in case["applicants"])
    if abs(declared - income) >= 1:
        scenarios.append(budget.scenario(
            "declared_income", "Si les revenus déclarés étaient retenus", income=declared, housing=housing,
            existing_credits=credits, assumptions=["Primes ponctuelles comptées comme revenu mensuel"], **common,
        ))
    for i, adj in enumerate(ctx.adjustments):
        scenarios.append(budget.scenario(
            f"adjustment_{i}", f"Si confirmé : {adj.label}",
            income=income + adj.income_delta, housing=housing, existing_credits=credits + adj.credits_delta,
            assumptions=[f"Chiffre issu de {adj.source}, pièce non fiable en l'état"], **common,
        ))
    return historical, scenarios


def _actions(findings, scenarios, status) -> list[Action]:
    seen, actions = set(), []
    for f in findings:
        if f.action and f.action.text not in seen:
            seen.add(f.action.text)
            actions.append(f.action)
    reviewed = scenarios[0]
    if status == "confirmed" and not reviewed.meets_rule:
        actions.append(Action(type="continue", text="Critère de reste à vivre non respecté dans tous les scénarios : "
                                                    "décision à l'agent (montant, durée ou revenus complémentaires)"))
    elif status == "confirmed":
        actions.append(Action(type="continue", text="Critère budgétaire respecté dans tous les scénarios : poursuivre la revue"))
    else:
        actions.append(Action(type="continue", text="Suspendre la décision jusqu'aux vérifications ci-dessus"))
    return actions


def _summary(case, historical, scenarios, status, findings) -> str:
    reviewed = scenarios[0]
    verdict = "respecté" if reviewed.meets_rule else "non respecté"
    text = (f"Reste à vivre revu {euros(reviewed.remaining_living_eur)} pour un seuil de {euros(reviewed.threshold_eur)} "
            f"(historique {euros(historical.remaining_living_eur)}) : critère {verdict}.")
    flips = [s for s in scenarios[1:] if s.meets_rule != reviewed.meets_rule]
    if status == "confirmed":
        text += " Le verdict ne change dans aucun scénario."
    elif flips:
        text += " Il s'inverse si : " + " ; ".join(f"{s.label.removeprefix('Si confirmé : ').removeprefix('Si ')} "
                                                   f"({euros(s.remaining_living_eur)})" for s in flips) + "."
    critical = sum(1 for f in findings if f.severity == "critical")
    if critical:
        text += f" {critical} point(s) critique(s) à lever avant décision."
    return text

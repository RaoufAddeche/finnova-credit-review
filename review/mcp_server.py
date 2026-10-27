"""MCP server: the review, offered to any AI agent (Claude Desktop, an IDE, ...).

Read-only by design. An AI agent may consult a review: the budget, the
scenarios, the findings and the income reconciliation. It may never record a
decision, because the decision stays with the human agent: "l'IA transcrit,
les règles vérifient, l'agent décide". No tool writes, and each one carries the
MCP `readOnlyHint` so the client can tell without reading the code.

Run over stdio: `python -m review.mcp_server`. Extraction defaults to the
offline mock unless EXTRACTION_PROVIDER is set explicitly.
"""

import os
from functools import lru_cache
from typing import Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from review import pipeline
from review.client import FinNovaClient
from review.config import CASE_IDS
from review.extraction import ExtractionProvider, get_provider
from review.models import Review

mcp = MCPServer(
    "finnova-review",
    instructions=(
        "Revue de dossiers de crédit FinNova, en lecture seule. Les outils restituent ce qui est établi, "
        "ce qui se contredit et ce qui reste à confirmer. Aucune décision ne peut être enregistrée ici : "
        "elle appartient à l'agent humain."
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


@lru_cache
def _client() -> FinNovaClient:
    return FinNovaClient()


@lru_cache
def _provider() -> ExtractionProvider:
    return get_provider() if os.getenv("EXTRACTION_PROVIDER") else get_provider("mock")


def _known(case_id: str) -> str:
    # ToolError, not ValueError: the SDK hides any other exception's message from the model.
    if case_id not in CASE_IDS:
        raise ToolError(f"Dossier inconnu : {case_id}. Dossiers disponibles : {', '.join(CASE_IDS)}.")
    return case_id


@lru_cache
def _case(case_id: str) -> dict:
    return _client().case(case_id)


@lru_cache
def _review(case_id: str) -> Review:
    """One review per case for the server's lifetime: the inputs do not change while it runs."""
    try:
        return pipeline.review_case(case_id, client=_client(), provider=_provider())
    except httpx.HTTPError as exc:
        raise ToolError(f"API FinNova indisponible pour {case_id} : {exc}") from exc


@mcp.tool(
    annotations=READ_ONLY,
    description=(
        "Liste les dossiers de crédit disponibles avec, pour chacun : emprunteurs, montant et durée du prêt, "
        "statut budgétaire après revue (confirmed / conditional / unresolved), reste à vivre revu, seuil "
        "applicable et nombre de points critiques."
    ),
)
def list_cases() -> list[dict]:
    cases = []
    for case_id in CASE_IDS:
        review, loan = _review(case_id), _case(case_id)["loan"]
        cases.append(
            {
                "case_id": case_id,
                "applicants": [i.name for i in review.incomes],
                "loan_amount_eur": loan["amount_eur"],
                "loan_term_months": loan["term_months"],
                "budget_status": review.budget_status,
                "reviewed_remaining_living_eur": review.scenarios[0].remaining_living_eur,
                "threshold_eur": review.scenarios[0].threshold_eur,
                "critical_count": sum(f.severity == "critical" for f in review.findings),
            }
        )
    return cases


@mcp.tool(
    annotations=READ_ONLY,
    description=(
        "Revue complète d'un dossier : synthèse, budget (historique, revu, seuil, statut), points d'attention "
        "avec leurs sources et l'incertitude restante, action recommandée, et tous les constats classés par "
        "nature (fact = établi, contradiction = pièces incompatibles, hypothesis = à confirmer). La décision "
        "reste à l'agent humain."
    ),
)
def review_case(case_id: str) -> dict:
    review = _review(_known(case_id))
    by_kind = {kind: [] for kind in ("contradiction", "hypothesis", "fact")}
    for f in review.findings:
        by_kind[f.kind].append(f.model_dump())
    return {**review.to_agent_format(), "findings": by_kind}


@mcp.tool(
    annotations=READ_ONLY,
    description=(
        "Constats d'un dossier, filtrables par nature (fact, contradiction, hypothesis) et par gravité minimale "
        "(info < warning < critical). Chaque constat donne ses sources, l'incertitude restante et l'action "
        "qui permettrait de le lever."
    ),
)
def get_findings(
    case_id: str,
    kind: Literal["fact", "contradiction", "hypothesis"] | None = None,
    min_severity: Literal["info", "warning", "critical"] | None = None,
) -> list[dict]:
    review = _review(_known(case_id))
    # SEVERITY_ORDER ranks critical first (0), so "at least" means "rank <= threshold".
    floor = pipeline.SEVERITY_ORDER[min_severity or "info"]
    return [
        f.model_dump()
        for f in review.findings
        if (kind is None or f.kind == kind) and pipeline.SEVERITY_ORDER[f.severity] <= floor
    ]


@mcp.tool(
    annotations=READ_ONLY,
    description=(
        "Budget d'un dossier : le calcul historique de l'API et les scénarios de la revue (budget revu, revenus "
        "déclarés, « si confirmé » pour chaque chiffre issu d'une pièce non fiable), chacun avec ses hypothèses, "
        "son reste à vivre, son seuil et le respect ou non de la règle."
    ),
)
def get_budget_scenarios(case_id: str) -> dict:
    review = _review(_known(case_id))
    return {
        "case_id": review.case_id,
        "budget_status": review.budget_status,
        "historical": review.historical.model_dump(),
        "scenarios": [s.model_dump() for s in review.scenarios],
    }


@mcp.tool(
    annotations=READ_ONLY,
    description=(
        "Rapprochement des revenus par emprunteur : revenu déclaré, revenu retenu (mois récurrent le plus bas), "
        "total récurrent par mois, et chaque versement avec son traitement (recurring, one_off, excluded) et "
        "la raison de ce traitement."
    ),
)
def get_income_reconciliation(case_id: str) -> list[dict]:
    review = _review(_known(case_id))
    return [
        {
            "applicant_id": i.applicant_id,
            "name": i.name,
            "declared_eur": i.declared_eur,
            "retained_eur": i.retained_eur,
            "monthly_recurring": i.monthly_recurring,
            "lines": [line.model_dump() for line in i.lines],
        }
        for i in review.incomes
    ]


if __name__ == "__main__":
    mcp.run()

"""Output shapes of the review.

Inputs are the FinNova API payloads, already validated by the API's own
schema, so they are handled as plain dicts. Everything the review *produces*
is typed here, because it is what the agent reads and what the tests assert.
"""

from typing import Literal

from pydantic import BaseModel, Field

# The three kinds the business rules ask to keep apart.
FindingKind = Literal["fact", "contradiction", "hypothesis"]
Severity = Literal["info", "warning", "critical"]


class Action(BaseModel):
    type: Literal["verify", "request_document", "correct", "escalate", "continue"]
    text: str


class Finding(BaseModel):
    kind: FindingKind
    severity: Severity
    title: str
    detail: str
    sources: list[str]
    # What would settle the point. Empty for a fact that needs nothing more.
    uncertainty: str = ""
    action: Action | None = None


class IncomeLine(BaseModel):
    """One income assignment and what the review did with it."""

    assignment_id: str
    month: str
    amount_eur: float
    label: str
    payer: str
    confidence: float
    treatment: Literal["recurring", "one_off", "excluded"]
    reason: str


class ApplicantIncome(BaseModel):
    applicant_id: str
    name: str
    declared_eur: float
    retained_eur: float | None
    monthly_recurring: dict[str, float]
    lines: list[IncomeLine]


class Scenario(BaseModel):
    key: str
    label: str
    income_eur: float
    housing_eur: float
    household_essential_eur: float
    existing_credit_instalments_eur: float
    new_credit_instalment_eur: float
    remaining_living_eur: float
    threshold_eur: float
    meets_rule: bool
    assumptions: list[str]


class DocumentCheck(BaseModel):
    document_id: str
    filename: str
    doc_type: str
    reliability: Literal["consistent", "inconsistent", "unreadable"]
    extracted: dict
    technical_signals: list[str] = Field(default_factory=list)


class Review(BaseModel):
    case_id: str
    as_of: str
    summary: str
    budget_status: Literal["confirmed", "conditional", "unresolved"]
    historical: Scenario
    scenarios: list[Scenario]
    incomes: list[ApplicantIncome]
    documents: list[DocumentCheck]
    findings: list[Finding]
    actions: list[Action]
    extraction_provider: str

    def to_agent_format(self) -> dict:
        """The optional output format suggested in examples/format_sortie_facultatif.json."""
        reviewed = self.scenarios[0]
        return {
            "case_id": self.case_id,
            "summary": self.summary,
            "budget": {
                "historical_eur": self.historical.remaining_living_eur,
                "reviewed_eur": reviewed.remaining_living_eur,
                "threshold_eur": reviewed.threshold_eur,
                "status": self.budget_status,
            },
            "attention_points": [
                {"observation": f.title + " : " + f.detail, "sources": f.sources, "uncertainty": f.uncertainty}
                for f in self.findings
                if f.severity != "info"
            ],
            "recommended_action": " ; ".join(a.text for a in self.actions),
        }

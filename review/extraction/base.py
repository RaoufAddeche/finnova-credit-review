"""The AI boundary.

An extraction provider has ONE job: read a document and transcribe what is
printed on it into ``DocumentExtraction``. It never sees the budget, the
thresholds, the other documents or the API data, and it is never asked
whether a document looks genuine. Every comparison happens downstream in
plain Python, where it is reproducible and testable.

Dates are kept *exactly as printed* (``"31/09/2026"``): validating them is a
business check, so the code owns it. A model asked for an ISO date would
silently "fix" an impossible date and erase the very signal we need.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel, Field


class AmountLine(BaseModel):
    label: str = Field(description="Line label exactly as printed")
    amount_eur: float = Field(description="Signed amount; debits are negative")


class LabelledValue(BaseModel):
    label: str
    value: str


class DocumentExtraction(BaseModel):
    issuer: str | None = Field(description="Organisation that issued the document")
    holder_name: str | None = Field(description="Employee, tenant or account holder")
    period_start: str | None = Field(description="Start of the period the document covers (payslip, statement), as printed; "
                                                         "not an 'applicable since' date")
    period_end: str | None = Field(description="End of the covered period, as printed")
    issued_at: str | None = Field(description="Issue date, as printed")
    effective_from: str | None = Field(description="'Applicable since' date, as printed")
    iban: str | None = Field(description="Account number printed on the document, spaces removed")
    recurring_net_eur: float | None = Field(
        description="Payslip: recurring net salary. Employer certificate: habitual net monthly income. "
                    "Null on any other document: a salary seen on a bank statement is an amount line")
    one_off_bonus_eur: float | None = Field(description="One-off or exceptional bonus")
    net_paid_eur: float | None = Field(description="Total net paid for the period")
    rent_eur: float | None = Field(description="Rent notice only: current monthly rent")
    previous_rent_eur: float | None = Field(description="Previous monthly rent")
    other_lines: list[AmountLine] = Field(description="Bank statement: every movement, credits included. "
                                                       "Empty on payslips, certificates and rent notices")
    # A list rather than a dict: strict JSON-schema modes reject open objects.
    other_fields: list[LabelledValue] = Field(description="Any other labelled value (references, closing date...)")


EXTRACTION_PROMPT = """You transcribe a financial supporting document (payslip, \
rent notice, employer certificate or bank statement) for a credit review team.

Rules:
- Transcribe only what is printed. Use null for anything absent. Never infer.
- Keep every date exactly as printed, even if it looks wrong.
- Amounts are numbers in euros; bank debits are negative.
- Do not assess the document, its authenticity or the applicant. Another \
component does that.
"""


class ExtractionProvider(ABC):
    name: str

    @abstractmethod
    def extract(self, pdf_path: Path) -> DocumentExtraction:
        ...

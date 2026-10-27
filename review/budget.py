"""Remaining-to-live (RAV) rule, transcribed from 02_Regles_Metier.pdf."""

from review.models import Scenario

# (applicants, max amount, max term) -> (threshold if both caps respected, threshold otherwise)
THRESHOLDS = {
    1: (15_000, 48, 1_000, 1_150),
    2: (25_000, 60, 1_450, 1_650),
}


def threshold(applicants: int, amount_eur: float, term_months: int) -> float:
    """Both caps (amount AND term) must hold for the lower threshold; either one exceeded raises it."""
    max_amount, max_term, low, high = THRESHOLDS[min(applicants, 2)]
    return low if amount_eur <= max_amount and term_months <= max_term else high


def scenario(
    key: str,
    label: str,
    *,
    income: float,
    housing: float,
    essentials: float,
    existing_credits: float,
    new_instalment: float,
    threshold_eur: float,
    assumptions: list[str],
) -> Scenario:
    rav = income - housing - essentials - existing_credits - new_instalment
    return Scenario(
        key=key,
        label=label,
        income_eur=income,
        housing_eur=housing,
        household_essential_eur=essentials,
        existing_credit_instalments_eur=existing_credits,
        new_credit_instalment_eur=new_instalment,
        remaining_living_eur=round(rav, 2),
        threshold_eur=threshold_eur,
        meets_rule=rav >= threshold_eur,
        assumptions=assumptions,
    )

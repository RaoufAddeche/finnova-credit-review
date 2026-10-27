import pytest

from review.budget import scenario, threshold


@pytest.mark.parametrize(
    "applicants, amount, term, expected",
    [
        (1, 12_000, 36, 1_000),  # CR-101
        (1, 15_000, 48, 1_000),  # both caps are inclusive
        (1, 15_001, 36, 1_150),  # amount exceeded
        (1, 12_000, 49, 1_150),  # term exceeded: OR, not AND
        (2, 24_000, 60, 1_450),  # CR-202, exactly on the term cap
        (2, 25_000, 61, 1_650),
        (2, 30_000, 36, 1_650),
    ],
)
def test_threshold(applicants, amount, term, expected):
    assert threshold(applicants, amount, term) == expected


def test_rav_formula_matches_historical_budgets():
    # The API's own snapshots must be reproduced exactly, or the formula is wrong.
    s = scenario(
        "h",
        "",
        income=2650,
        housing=600,
        essentials=450,
        existing_credits=180,
        new_instalment=390,
        threshold_eur=1000,
        assumptions=[],
    )
    assert s.remaining_living_eur == 1030 and s.meets_rule
    s = scenario(
        "h",
        "",
        income=4800,
        housing=950,
        essentials=850,
        existing_credits=410,
        new_instalment=480,
        threshold_eur=1450,
        assumptions=[],
    )
    assert s.remaining_living_eur == 2110


def test_rule_is_greater_or_equal():
    s = scenario(
        "x",
        "",
        income=1000,
        housing=0,
        essentials=0,
        existing_credits=0,
        new_instalment=0,
        threshold_eur=1000,
        assumptions=[],
    )
    assert s.meets_rule

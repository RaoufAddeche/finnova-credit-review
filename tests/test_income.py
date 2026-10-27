from review.income import reconcile

EMPLOYMENT = {"known_salary_payers": ["Acme SRL", "Acme Payroll"]}
APPLICANT = {"id": "AP-1", "name": "Test", "declared_net_monthly_income_eur": 2000}


def row(id, month, amount, label, payer="Acme SRL", confidence=0.95, employer=True):
    return {
        "assignment_id": id,
        "month": month,
        "amount_eur": amount,
        "payment_label": label,
        "payer_name": payer,
        "confidence": confidence,
        "signals": {"matches_declared_employer": employer},
    }


def test_split_salary_is_summed_per_month():
    inc = reconcile(
        APPLICANT,
        EMPLOYMENT,
        [
            row("a", "2026-07", 1700, "PAIE 07 PART1"),
            row("b", "2026-07", 620, "PAIE 07 SOLDE"),
            row("c", "2026-08", 2320, "SALAIRE 08"),
        ],
    )
    assert inc.monthly_recurring == {"2026-07": 2320, "2026-08": 2320}
    assert inc.retained_eur == 2320


def test_high_confidence_bonus_is_not_recurring():
    inc = reconcile(
        APPLICANT,
        EMPLOYMENT,
        [
            row("a", "2026-09", 2000, "SALAIRE 09"),
            row("b", "2026-09", 330, "PRIME SEPT", confidence=0.99),
        ],
    )
    assert inc.retained_eur == 2000
    assert inc.lines[1].treatment == "one_off"


def test_known_alias_is_retained_despite_lower_score():
    inc = reconcile(
        APPLICANT, EMPLOYMENT, [row("a", "2026-07", 1950, "PAYROLL 07", payer="Acme Payroll", confidence=0.82)]
    )
    assert inc.retained_eur == 1950


def test_private_transfer_tagged_salary_is_excluded():
    inc = reconcile(
        APPLICANT,
        EMPLOYMENT,
        [
            row("a", "2026-08", 1950, "SALAIRE 08"),
            row("b", "2026-08", 500, "VIREMENT FAMILLE", payer="Private Transfer", confidence=0.24, employer=False),
        ],
    )
    assert inc.retained_eur == 1950
    assert inc.lines[1].treatment == "excluded"


def test_retained_income_is_the_prudent_month():
    inc = reconcile(APPLICANT, EMPLOYMENT, [row("a", "2026-07", 2100, "SALAIRE"), row("b", "2026-08", 1900, "SALAIRE")])
    assert inc.retained_eur == 1900

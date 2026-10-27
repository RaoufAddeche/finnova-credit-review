"""End-to-end on the two real cases: the conclusions the agent must see."""


def test_cr101_fails_in_every_scenario(review):
    r = review("CR-101")
    assert r.historical.remaining_living_eur == 1030
    assert r.scenarios[0].remaining_living_eur == 580  # 2320 - 720 - 450 - 180 - 390
    assert r.budget_status == "confirmed"
    assert not any(s.meets_rule for s in r.scenarios)


def test_cr101_uses_new_rent_and_excludes_bonus(review):
    r = review("CR-101")
    assert r.scenarios[0].housing_eur == 720
    assert r.incomes[0].retained_eur == 2320


def test_cr202_is_conditional_on_the_car_loan(review):
    r = review("CR-202")
    reviewed = r.scenarios[0]
    assert reviewed.income_eur == 2600 + 1950
    assert reviewed.remaining_living_eur == 1860 and reviewed.meets_rule
    car = next(s for s in r.scenarios if "Crédit auto" in s.label)
    assert car.remaining_living_eur == 1430 and not car.meets_rule
    assert r.budget_status == "conditional"


def test_cr202_flags_the_certificate_and_statement_not_the_payslips(review):
    r = review("CR-202")
    reliability = {d.document_id: d.reliability for d in r.documents}
    assert reliability["DOC-B-ATT"] == "inconsistent"
    assert reliability["DOC-B-REL"] == "inconsistent"
    assert reliability["DOC-B2-09"] == "consistent"
    assert reliability["DOC-B1-09"] == "consistent"


def test_flagged_figures_never_enter_the_reviewed_budget(review):
    r = review("CR-202")
    # 2 450 € from the certificate and the 430 € loan only appear in "if confirmed" scenarios.
    assert r.scenarios[0].income_eur == 4550
    assert r.scenarios[0].existing_credit_instalments_eur == 410


def test_wording_never_concludes_to_fraud(review):
    for case_id in ("CR-101", "CR-202"):
        text = review(case_id).model_dump_json().lower()
        assert "fraude" not in text and "fraud" not in text

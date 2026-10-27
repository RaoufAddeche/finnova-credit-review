from review.checks import iban_is_valid, parse_date


def test_iban_checksum():
    assert iban_is_valid("BE68539007547034")
    assert iban_is_valid("BE68 5390 0754 7034")
    assert not iban_is_valid("BE68539007547035")  # one digit off: printed on two CR-202 documents


def test_impossible_date():
    assert parse_date("30/09/2026") is not None
    assert parse_date("31/09/2026") is None

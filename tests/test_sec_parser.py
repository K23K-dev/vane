from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from quantdesk.sec.parser import parse_form4_xml

FIXTURES = Path(__file__).parent / "fixtures"


def parse_fixture(name: str):
    return parse_form4_xml(
        (FIXTURES / name).read_text(encoding="utf-8"),
        accession_number="0000000000-26-000001",
        filing_url="https://www.sec.gov/Archives/example.xml",
    )


def test_parses_issuer_multiple_owners_and_roles() -> None:
    filing = parse_fixture("form4_multi_owner.xml")

    assert filing.document_type == "4"
    assert filing.period_of_report == date(2026, 7, 15)
    assert filing.issuer_cik == "0000320193"
    assert filing.issuer_name == "Example Devices, Inc."
    assert filing.issuer_ticker == "EXMP"

    assert len(filing.owners) == 2
    chief_executive, chief_financial = filing.owners

    assert chief_executive.cik == "0001000001"
    assert chief_executive.name == "DOE JANE A"
    chief_executive_role = chief_executive.role.lower()
    assert "director" in chief_executive_role
    assert "chief executive officer" in chief_executive_role
    assert "10%" in chief_executive_role

    assert chief_financial.cik == "0001000002"
    assert chief_financial.name == "SMITH JOHN B"
    assert "chief financial officer" in chief_financial.role.lower()


def test_parses_every_nonderivative_purchase_and_sale() -> None:
    filing = parse_fixture("form4_multi_owner.xml")

    assert len(filing.transactions) == 2
    purchase, sale = filing.transactions

    assert purchase.code == "P"
    assert purchase.transaction_date == date(2026, 7, 15)
    assert purchase.security_title == "Common Stock"
    assert purchase.shares == Decimal("1250")
    assert purchase.price == Decimal("80.25")
    assert purchase.value == Decimal("100312.50")
    assert purchase.post_transaction_shares == Decimal("11250")
    assert purchase.ownership == "D"
    assert purchase.nature_of_ownership is None
    assert purchase.derivative is False

    assert sale.code == "S"
    assert sale.transaction_date == date(2026, 7, 16)
    assert sale.shares == Decimal("400.5")
    assert sale.price == Decimal("82.10")
    assert sale.value == Decimal("32881.050")
    assert sale.post_transaction_shares == Decimal("10849.5")
    assert sale.ownership == "I"
    assert sale.nature_of_ownership == "By family trust"
    assert sale.derivative is False


def test_keeps_derivative_purchases_and_sales_but_excludes_other_codes() -> None:
    filing = parse_fixture("form4_derivative_and_excluded.xml")

    # G, A, and M transactions in the same document are deliberately ignored.
    assert [transaction.code for transaction in filing.transactions] == ["P", "S"]
    assert all(transaction.derivative for transaction in filing.transactions)

    purchase, sale = filing.transactions
    assert purchase.security_title == "Employee Stock Option"
    assert purchase.shares == Decimal("300")
    assert purchase.price == Decimal("5.50")
    assert purchase.value == Decimal("1650.00")

    assert sale.security_title == "Restricted Stock Unit"
    assert sale.shares == Decimal("200")
    assert sale.price == Decimal("51.75")
    assert sale.value == Decimal("10350.00")


def test_missing_or_empty_price_is_none_and_does_not_invent_value() -> None:
    filing = parse_fixture("form4_missing_price.xml")

    assert [transaction.code for transaction in filing.transactions] == ["P", "S"]
    for transaction in filing.transactions:
        assert transaction.price is None
        assert transaction.value is None


def test_marks_amendments_and_parses_the_corrected_transaction() -> None:
    original = parse_fixture("form4_original.xml")
    amendment = parse_fixture("form4_amendment.xml")

    assert original.document_type == "4"
    assert original.is_amendment is False
    assert original.transactions[0].shares == Decimal("1000")

    assert amendment.document_type == "4/A"
    assert amendment.is_amendment is True
    assert amendment.original_submission_date == date(2026, 4, 3)
    assert amendment.transactions[0].shares == Decimal("1250")


def test_rejects_malformed_xml_with_a_clear_parse_error() -> None:
    with pytest.raises(ValueError, match="(?i)(form 4|ownership|xml|parse)"):
        parse_form4_xml(
            "<ownershipDocument><issuer>",
            accession_number="0000000000-26-000001",
            filing_url="https://www.sec.gov/Archives/example.xml",
        )

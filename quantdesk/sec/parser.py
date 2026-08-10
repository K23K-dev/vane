from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Iterable
from xml.etree import ElementTree

from quantdesk.errors import FilingParseError


@dataclass(frozen=True, slots=True)
class ReportingOwner:
    cik: str | None
    name: str
    role: str


@dataclass(frozen=True, slots=True)
class ParsedTransaction:
    code: str
    derivative: bool
    transaction_date: date
    security_title: str
    shares: Decimal | None
    price: Decimal | None
    value: Decimal | None
    post_transaction_shares: Decimal | None
    ownership: str | None
    nature_of_ownership: str | None
    row_index: int


@dataclass(frozen=True, slots=True)
class ParsedForm4:
    accession_number: str
    filing_url: str
    document_type: str
    is_amendment: bool
    period_of_report: date | None
    original_submission_date: date | None
    issuer_cik: str | None
    issuer_name: str | None
    issuer_ticker: str | None
    owners: tuple[ReportingOwner, ...]
    transactions: tuple[ParsedTransaction, ...]
    filing_date: date | None
    accepted_at: datetime | None
    warnings: tuple[str, ...] = ()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(
    element: ElementTree.Element | None, name: str
) -> ElementTree.Element | None:
    if element is None:
        return None
    for candidate in element:
        if _local_name(candidate.tag) == name:
            return candidate
    return None


def _children(
    element: ElementTree.Element | None, name: str
) -> Iterable[ElementTree.Element]:
    if element is None:
        return ()
    return (candidate for candidate in element if _local_name(candidate.tag) == name)


def _node(element: ElementTree.Element | None, path: str) -> ElementTree.Element | None:
    current = element
    for part in path.split("/"):
        current = _child(current, part)
        if current is None:
            return None
    return current


def _text(
    element: ElementTree.Element | None, path: str, default: str | None = None
) -> str | None:
    target = _node(element, path)
    if target is None or target.text is None:
        return default
    value = target.text.strip()
    return value or default


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    normalized = value.strip().replace(",", "").replace("$", "")
    if normalized in {"", "--", "N/A", "n/a"}:
        return None
    negative = normalized.startswith("(") and normalized.endswith(")")
    if negative:
        normalized = normalized[1:-1]
    try:
        parsed = Decimal(normalized)
        return -parsed if negative else parsed
    except InvalidOperation:
        return None


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "y", "yes"}


def _owner_role(owner: ElementTree.Element) -> str:
    relationship = _child(owner, "reportingOwnerRelationship")
    roles: list[str] = []
    if _truthy(_text(relationship, "isDirector")):
        roles.append("Director")
    if _truthy(_text(relationship, "isOfficer")):
        roles.append(_text(relationship, "officerTitle", "Officer") or "Officer")
    if _truthy(_text(relationship, "isTenPercentOwner")):
        roles.append("10% owner")
    if _truthy(_text(relationship, "isOther")):
        roles.append(_text(relationship, "otherText", "Other") or "Other")
    # Some filings supply a title but omit or incorrectly encode isOfficer.
    officer_title = _text(relationship, "officerTitle")
    if officer_title and officer_title not in roles:
        roles.append(officer_title)
    return ", ".join(dict.fromkeys(roles)) or "Role not reported"


def _parse_transaction(
    element: ElementTree.Element, *, derivative: bool, row_index: int
) -> ParsedTransaction | None:
    code = (_text(element, "transactionCoding/transactionCode") or "").upper()
    if code not in {"P", "S"}:
        return None
    transaction_date = _date(_text(element, "transactionDate/value"))
    if transaction_date is None:
        return None

    shares = _decimal(_text(element, "transactionAmounts/transactionShares/value"))
    price = _decimal(
        _text(element, "transactionAmounts/transactionPricePerShare/value")
    )
    value = abs(shares * price) if shares is not None and price is not None else None
    return ParsedTransaction(
        code=code,
        derivative=derivative,
        transaction_date=transaction_date,
        security_title=_text(element, "securityTitle/value", "Security not reported")
        or "Security not reported",
        shares=shares,
        price=price,
        value=value,
        post_transaction_shares=_decimal(
            _text(
                element,
                "postTransactionAmounts/sharesOwnedFollowingTransaction/value",
            )
        ),
        ownership=_text(element, "ownershipNature/directOrIndirectOwnership/value"),
        nature_of_ownership=_text(element, "ownershipNature/natureOfOwnership/value"),
        row_index=row_index,
    )


def parse_form4_xml(
    xml: str | bytes,
    *,
    accession_number: str,
    filing_url: str,
    form: str | None = None,
    filing_date: date | None = None,
    accepted_at: datetime | None = None,
) -> ParsedForm4:
    """Parse only open-market/private purchases (P) and sales (S) from Form 4 XML."""

    try:
        root = ElementTree.fromstring(xml)
    except (ElementTree.ParseError, ValueError, TypeError) as exc:
        raise FilingParseError("Unable to parse Form 4 ownership XML") from exc
    if _local_name(root.tag) != "ownershipDocument":
        raise FilingParseError("Document is not Form 4 ownership XML")

    document_type = (_text(root, "documentType") or form or "4").upper()
    owners = tuple(
        ReportingOwner(
            cik=_text(owner, "reportingOwnerId/rptOwnerCik"),
            name=_text(owner, "reportingOwnerId/rptOwnerName", "Unknown insider")
            or "Unknown insider",
            role=_owner_role(owner),
        )
        for owner in _children(root, "reportingOwner")
    )

    transactions: list[ParsedTransaction] = []
    dropped_missing_date = 0
    row_index = 0
    table_specs = (
        ("nonDerivativeTable", "nonDerivativeTransaction", False),
        ("derivativeTable", "derivativeTransaction", True),
    )
    for table_name, transaction_name, derivative in table_specs:
        table = _child(root, table_name)
        for transaction_element in _children(table, transaction_name):
            code = (
                _text(transaction_element, "transactionCoding/transactionCode") or ""
            ).upper()
            parsed = _parse_transaction(
                transaction_element, derivative=derivative, row_index=row_index
            )
            row_index += 1
            if parsed is not None:
                transactions.append(parsed)
            elif code in {"P", "S"}:
                dropped_missing_date += 1

    warnings: list[str] = []
    if dropped_missing_date:
        warnings.append(
            f"Ignored {dropped_missing_date} P/S transaction(s) without a valid date."
        )
    if not owners:
        warnings.append("The filing did not identify a reporting owner.")

    return ParsedForm4(
        accession_number=accession_number,
        filing_url=filing_url,
        document_type=document_type,
        is_amendment=document_type.endswith("/A"),
        period_of_report=_date(_text(root, "periodOfReport")),
        original_submission_date=_date(_text(root, "dateOfOriginalSubmission")),
        issuer_cik=_text(root, "issuer/issuerCik"),
        issuer_name=_text(root, "issuer/issuerName"),
        issuer_ticker=_text(root, "issuer/issuerTradingSymbol"),
        owners=owners,
        transactions=tuple(transactions),
        filing_date=filing_date,
        accepted_at=accepted_at,
        warnings=tuple(warnings),
    )

"""Currency and rate checks shared by conversion, spend and reporting reads."""

import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


def currency_code(value: Any) -> str | None:
    code = value.strip().upper() if isinstance(value, str) else ""
    return code if len(code) == 3 and code.isascii() and code.isalpha() else None


def finite_amount(value: Any) -> Decimal | None:
    try:
        amount = Decimal(str(value))
        return amount if amount.is_finite() else None
    except (ValueError, InvalidOperation):
        return None


def stored_rate(rate: Decimal) -> Decimal | None:
    """Match both ledgers' NUMERIC(18,8) before persisting JSON evidence."""
    if not rate.is_finite() or rate <= 0 or rate >= 10**10:
        return None
    rounded = rate.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
    return rounded.normalize() if 0 < rounded < 10**10 else None


def evidenced_rate(row: dict, source_field: str) -> Decimal | None:
    source = currency_code(row.get(source_field))
    target = currency_code(row.get("normalized_currency"))
    if not source or not target:
        return None
    if source == target:
        return Decimal(1)
    provenance = row.get("provenance")
    if isinstance(provenance, str):
        try:
            provenance = json.loads(provenance)
        except ValueError:
            return None
    fx = provenance.get("fx_conversion") if isinstance(provenance, dict) else None
    if not isinstance(fx, dict) or fx.get("priced") is not True:
        return None
    for key, expected in (("quote_currency", source), ("base_currency", target)):
        if key in fx and currency_code(fx[key]) != expected:
            return None
    rate = finite_amount(row.get("exchange_rate"))
    evidence = finite_amount(fx.get("exchange_rate"))
    if rate is None or rate <= 0 or evidence is None:
        return None
    # Earlier JSON rows can retain more digits than the database column.
    if rate != evidence and rate != stored_rate(evidence):
        return None
    return rate


def normalized_amount(row: dict, field: str, source_field: str) -> Decimal | None:
    amount = finite_amount(row.get(field))
    rate = evidenced_rate(row, source_field)
    return amount * rate if amount is not None and rate is not None else None

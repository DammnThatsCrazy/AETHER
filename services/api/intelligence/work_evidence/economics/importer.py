"""Records from a spreadsheet (EC-02). One kind per file, one record per row.

Column names are the field names, with a dot for a nested field:
``money.amount``, ``money.asset``. Several values in one cell are separated by
``;``. An empty cell means that the field is absent. Nothing is converted or
rounded, and an unknown column is an error, so a typing mistake is never lost.
"""
from __future__ import annotations

import csv
import io
from typing import Any

from ..contracts import ContractError
from .contracts import KINDS, parse_record

MAX_ROWS = 500
_LISTS = frozenset({"allowed_payees", "allowed_networks", "organizations"})
_NUMBERS = frozenset({"decimals", "period_days", "retention_days", "position"})
_YES_NO = {"true": True, "yes": True, "false": False, "no": False}
_FLAGS = frozenset({"bills_complete", "receipts_complete"})


def read_csv(kind: str, text: str) -> dict[str, Any]:
    """The rows as records, with every row that cannot be read and why."""
    if kind not in KINDS:
        raise ContractError(f"unknown kind {kind!r}")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    try:
        rows = list(reader)
    except csv.Error as exc:
        raise ContractError(f"the file is not a readable CSV: {exc}") from None
    if not rows:
        raise ContractError("the file has no rows")
    if len(rows) > MAX_ROWS:
        raise ContractError(f"a file holds at most {MAX_ROWS} rows")
    records, errors = [], []
    for number, row in enumerate(rows, start=2):  # row 1 is the header
        try:
            if None in row or None in row.values():
                raise ContractError("the row does not have the same number of cells as the header")
            record = _record(kind, row)
            parse_record(record)
            records.append(record)
        except ContractError as exc:
            errors.append({"row": number, "error": str(exc)})
    return {"kind": kind, "rows": len(rows), "records": records, "errors": errors}


def _record(kind: str, row: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind}
    for name, cell in row.items():
        value = cell.strip()
        if not value:
            continue
        head, _, leaf = name.strip().partition(".")
        if leaf:
            nested = out.setdefault(head, {})
            if not isinstance(nested, dict):
                raise ContractError(f"{head} is given twice")
            nested[leaf] = _value(leaf, value)
        else:
            out[head] = _value(head, value)
    if out["kind"] != kind:
        raise ContractError(f"this row is a {out['kind']} in a file of {kind} records")
    return out


def _value(name: str, value: str) -> Any:
    if name in _LISTS:
        return [part.strip() for part in value.split(";") if part.strip()]
    if name in _FLAGS:
        if value.lower() not in _YES_NO:
            raise ContractError(f"{name} must be yes or no")
        return _YES_NO[value.lower()]
    if name in _NUMBERS:
        if not value.isascii() or not value.isdigit():
            raise ContractError(f"{name} must be a whole number")
        return int(value)
    return value


__all__ = ["MAX_ROWS", "read_csv"]

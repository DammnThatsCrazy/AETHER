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


def resolve_conversion_rate(
    source_currency: str, normalized_currency: str
) -> dict[str, Any]:
    """Resolve a REAL source→normalized FX rate via value.value.price_sources.

    Program 5 (multi-currency) M2. ``exchange_rate`` follows the platform
    convention ``normalized_value = native_value * exchange_rate`` — i.e. the
    value of ONE source-currency unit expressed in ``normalized_currency``.
    Because price_sources is a USD price registry, the rate is derived from the
    two USD legs (``source_usd / normalized_usd``); for the common
    USD-normalized case ``normalized_usd == 1`` so the source USD rate is used
    directly.

    Returns ``{exchange_rate, conversion_source, method, priced_at, unpriced}``
    (``exchange_rate`` is a text-decimal for the NUMERIC column, or None when
    unpriced). ``unpriced`` is True when a real rate is genuinely unavailable —
    the caller must then NOT fabricate a foreign 1.0 (M1 invariant) and records
    the row as unpriced / None-sourced. Same-currency callers never reach here.
    Values are Decimal end-to-end; no float ever touches a money/rate value.
    """
    # Lazy import keeps module import cheap and avoids any import-time cycle;
    # fx_provider.register() idempotently wires the M1 snapshot FX provider into
    # the shared registry so a real rate is resolvable on this write path even
    # when no separate startup hook has imported it yet.
    from value.value import fx_provider, price_sources

    fx_provider.register()

    _unpriced = {
        "exchange_rate": None,
        "conversion_source": None,
        "method": "unpriced",
        "priced_at": None,
        "unpriced": True,
    }

    source_leg = price_sources.price(Decimal(1), source_currency)
    normalized_leg = price_sources.price(Decimal(1), normalized_currency)
    if (
        source_leg is None
        or normalized_leg is None
        or source_leg.get("conversion_rate") is None
        or normalized_leg.get("conversion_rate") is None
    ):
        return _unpriced

    source_usd = Decimal(source_leg["conversion_rate"])
    normalized_usd = Decimal(normalized_leg["conversion_rate"])
    if not normalized_usd.is_finite() or normalized_usd <= 0:
        return _unpriced

    rate = stored_rate(source_usd / normalized_usd)
    if rate is None:
        return _unpriced
    source = source_leg.get("conversion_source")
    if normalized_currency != "USD":
        # Cross rate: provenance names both legs it was derived from.
        source = f"{source}/{normalized_leg.get('conversion_source')}"
    return {
        "exchange_rate": format(rate, "f"),
        "conversion_source": source,
        "method": source_leg.get("valuation_method") or "fx_rate",
        "priced_at": source_leg.get("priced_at"),
        "unpriced": False,
    }

"""Explicit asset and market resolution. A wrapped or bridged token is never its underlying asset."""
from __future__ import annotations

import re

ASSETS = (
    "BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE", "AVAX", "DOT", "LINK", "LTC", "BCH", "UNI", "ATOM", "NEAR",
    "APT", "ARB", "OP", "SUI", "AAVE", "TRX", "TON", "HYPE", "XLM", "FIL",
)
CASH = ("USD", "USDT", "USDC", "EUR", "GBP", "DAI", "PYUSD")
CODES = frozenset((*ASSETS, *CASH, "EURC", "POL", "OKB", "KCS", "BGB", "GT"))

# Kraken's documented legacy codes. A suffix marks staked or reward balances and stays unlisted.
KRAKEN = {"XXBT": "BTC", "XBT": "BTC", "XETH": "ETH", "XXRP": "XRP", "XLTC": "LTC", "XXDG": "DOGE", "XDG": "DOGE",
          "XXLM": "XLM", "ZUSD": "USD", "ZEUR": "EUR", "ZGBP": "GBP"}

# (EVM chain ID, contract): asset code, form
TOKENS = {
    (1, "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"): ("USDC", "native"),
    (8453, "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"): ("USDC", "native"),
    (42161, "0xaf88d065e77c8cc2239327c5edb3a432268e5831"): ("USDC", "native"),
    (10, "0x0b2c639c533813f4aa9d7837caf62653d097ff85"): ("USDC", "native"),
    (137, "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359"): ("USDC", "native"),
    (42161, "0xff970a61a04b1ca14834a43f5de4533ebddb5cc8"): ("USDC.e", "bridged"),
    (10, "0x7f5c764cbc14f9669b88837ca1490cca17c31607"): ("USDC.e", "bridged"),
    (137, "0x2791bca1f2de4661ed88a30c99a7a9449aa84174"): ("USDC.e", "bridged"),
    (1, "0xdac17f958d2ee523a2206206994597c13d831ec7"): ("USDT", "native"),
    (1, "0x6b175474e89094c44da98b954eedeac495271d0f"): ("DAI", "native"),
    (1, "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"): ("WETH", "wrapped"),
    (1, "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599"): ("WBTC", "wrapped"),
}


def resolve_token(chain_id: int, address: str) -> dict | None:
    """Return a CAIP-19 identity for a known contract. An unknown contract stays unknown."""
    if type(chain_id) is not int or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address):
        raise ValueError("expected a chain ID and contract address")
    known = TOKENS.get((chain_id, address.lower()))
    if not known:
        return None
    return {"asset": known[0], "form": known[1], "caip19": f"eip155:{chain_id}/erc20:{address.lower()}"}


def resolve_asset(venue: str, code: str) -> str | None:
    if venue == "kraken":
        code = KRAKEN.get(code, code)
    return code if code in CODES else None


# Each venue's own spelling. The quote stays in the name: USDT and USDC contracts are separate markets.
_SPOT = {"binance": "{b}{q}", "bybit": "{b}{q}", "bitget": "{b}{q}", "okx": "{b}-{q}", "kucoin": "{b}-{q}",
         "gateio": "{b}_{q}", "coinbase": "{b}-{q}", "robinhood": "{b}-{q}"}
_PERP = {"binance": (("{b}USDT", "USDT"), ("{b}USDC", "USDC")), "bybit": (("{b}USDT", "USDT"),),
         "okx": (("{b}-USDT-SWAP", "USDT"),), "hyperliquid": (("{b}", "USD"),), "dydx": (("{b}-USD", "USD"),),
         "deribit": (("{b}_USDC-PERPETUAL", "USDC"),), "lighter": (("{b}", "USD"),)}


def markets(venue: str, kind: str) -> dict[str, dict[str, str]]:
    """The complete reviewed symbol table for a venue. Nothing outside it resolves."""
    table = {}
    for base in ASSETS:
        if kind == "spot" and venue in _SPOT:
            for quote in CASH[:4]:
                table[_SPOT[venue].format(b=base, q=quote)] = {
                    "instrument": f"{base}-{quote}", "base": base, "quote": quote, "kind": kind}
        elif kind == "perp" and venue in _PERP:
            for pattern, quote in _PERP[venue]:
                name = f"{base}-PERP" if venue in {"hyperliquid", "dydx", "lighter"} else f"{base}-{quote}-PERP"
                table[pattern.format(b=base)] = {"instrument": name, "base": base, "quote": quote, "kind": kind}
    return table


def resolve_market(venue: str, symbol: str, kind: str = "spot") -> dict[str, str] | None:
    return markets(venue, kind).get(symbol)

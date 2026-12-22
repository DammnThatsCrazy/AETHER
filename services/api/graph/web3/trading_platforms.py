"""Trading platform references and exact matching.

Aether recognises the wallet app, aggregator, venue and pool named in a trading
report from four label sources:

* ``registry``: the built-in references in
  ``packages/shared/contracts/trading-platform-registry.json`` (all workspaces);
* ``tenant_registry``: references a workspace manages (that workspace only);
* ``tenant_dune``: a workspace's own approved Dune results (that workspace only);
* ``olympus_dune``: Olympus Labs operator Dune results (eligible workspaces only).

Matching is exact. A step names a platform by ID (or alias), by exact hostname,
or by chain-qualified contract. EVM addresses compare case-insensitively; every
other chain (Solana included) keeps its case. Nothing matches by prefix,
subdomain or fuzzy name. A key that no permitted source knows is ``unknown``;
a key that permitted sources map to two different platforms is ``ambiguous``.
A label identifies a platform. It never establishes a trade, an integration or
who owns a portfolio.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Literal, Optional

LabelSource = Literal["registry", "tenant_registry", "tenant_dune", "olympus_dune"]
LABEL_SOURCES: tuple[LabelSource, ...] = ("registry", "tenant_registry", "tenant_dune", "olympus_dune")
MAX_ROUTE_STEPS = 16
ROUTE_ROLES = (
    "wallet_app", "aggregator", "venue", "pool", "protocol", "bridge", "broker",
    "launchpad", "reporting_source", "other",
)

_REPO_ROOT = Path(__file__).resolve().parents[4]
_CONTRACT = _REPO_ROOT / "packages" / "shared" / "contracts" / "trading-platform-registry.json"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_HOST_RE = re.compile(r"^(?=.{1,253}$)[a-z0-9-]+(\.[a-z0-9-]+)+$")

# Chains whose account addresses are hex and case-insensitive. Kept local so the
# matcher has no registry I/O; extend with the chain seed's ``vm_family == "evm"``.
_EVM_CHAINS = frozenset({
    "ethereum", "bnb-chain", "avalanche", "fantom", "gnosis", "celo", "moonbeam",
    "arbitrum-one", "optimism", "base", "polygon", "polygon-zkevm", "zksync-era",
    "linea", "scroll", "mantle", "blast", "mode", "unichain", "sei", "hyperevm",
    "berachain", "sonic", "abstract", "ink", "worldchain", "monad",
})
_CHAIN_ALIASES = {
    "eth": "ethereum", "mainnet": "ethereum", "1": "ethereum", "bsc": "bnb-chain",
    "bnb": "bnb-chain", "56": "bnb-chain", "arbitrum": "arbitrum-one", "42161": "arbitrum-one",
    "10": "optimism", "op": "optimism", "8453": "base", "137": "polygon", "matic": "polygon",
    "43114": "avalanche", "avax": "avalanche", "sol": "solana", "solana-mainnet": "solana",
}


class LabelError(ValueError):
    """A label row or lookup key that cannot be used."""


def normalize_chain(chain_id: Any) -> str:
    # A chain is a name or a numeric chain ID; an object, list or flag is
    # refused rather than stringified into a chain nothing can match.
    if chain_id is not None and (isinstance(chain_id, bool) or not isinstance(chain_id, (str, int))):
        raise LabelError("chain_id_invalid")
    raw = str(chain_id or "").strip().lower()
    if not raw:
        raise LabelError("chain_id_required")
    if len(raw) > 64:
        raise LabelError("chain_id_invalid")
    return _CHAIN_ALIASES.get(raw, raw)


def is_evm_chain(chain_id: str) -> bool:
    return chain_id in _EVM_CHAINS


def normalize_address(chain_id: str, address: Any) -> str:
    value = str(address or "").strip()
    if not value or len(value) > 128 or any(c.isspace() for c in value):
        raise LabelError("contract_address_invalid")
    if is_evm_chain(chain_id):
        if not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
            raise LabelError("contract_address_invalid")
        return value.lower()
    return value


def normalize_id(value: Any) -> str:
    key = str(value or "").strip().lower()
    if not _ID_RE.fullmatch(key):
        raise LabelError("platform_id_invalid")
    return key


def normalize_hostname(value: Any) -> str:
    host = str(value or "").strip().lower().rstrip(".")
    if "://" in host or "/" in host or ":" in host:
        raise LabelError("hostname_invalid")
    if not _HOST_RE.fullmatch(host):
        raise LabelError("hostname_invalid")
    return host


@dataclass(frozen=True)
class PlatformLabel:
    platform_id: str
    display_name: str
    category: str
    source: LabelSource
    group: str = "label"
    aliases: tuple[str, ...] = ()
    hostnames: tuple[str, ...] = ()
    contracts: tuple[tuple[str, str], ...] = ()
    label_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform_id": self.platform_id,
            "display_name": self.display_name,
            "category": self.category,
            "group": self.group,
            "source": self.source,
            "aliases": list(self.aliases),
            "hostnames": list(self.hostnames),
            "contracts": [{"chain_id": c, "contract_address": a} for c, a in self.contracts],
        }


def _text_list(value: Any, code: str) -> list[Any]:
    """A column of names: comma or space separated text, or a list. Anything
    else (a number, an object) is refused, never iterated or stringified."""
    if not value:
        return []
    if isinstance(value, str):
        return [v for v in re.split(r"[,\s]+", value) if v]
    if isinstance(value, (list, tuple)):
        return list(value)
    raise LabelError(code)


def label_from_row(row: dict[str, Any], source: LabelSource) -> PlatformLabel:
    """Build a label from a tenant registry row or a Dune result row.

    Accepted columns: ``platform_id`` (or ``project``), ``label`` (or
    ``display_name``), ``category``, optional ``aliases``, ``domain`` (or
    ``hostnames``), and ``chain_id`` (or ``blockchain``) with ``contract_address``
    (or ``project_contract_address``).
    """
    if source == "registry":
        raise LabelError("registry_labels_are_built_in")
    platform_id = normalize_id(row.get("platform_id") or row.get("project"))
    display = row.get("label") or row.get("display_name") or row.get("project") or ""
    display = display.strip() if isinstance(display, str) else ""
    category = str(row.get("category") or "").strip().lower()
    if not display or len(display) > 128:
        raise LabelError("label_required")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", category):
        raise LabelError("category_invalid")
    aliases = _text_list(row.get("aliases"), "aliases_invalid")
    hosts = _text_list(row.get("hostnames") or ([row["domain"]] if row.get("domain") else []), "hostnames_invalid")
    contracts: list[tuple[str, str]] = []
    address = row.get("contract_address") or row.get("project_contract_address")
    chain = row.get("chain_id") or row.get("blockchain")
    if address or chain:
        chain_id = normalize_chain(chain)
        contracts.append((chain_id, normalize_address(chain_id, address)))
    return PlatformLabel(
        platform_id=platform_id,
        display_name=display,
        category=category,
        source=source,
        aliases=tuple(sorted({normalize_id(a) for a in aliases} - {platform_id})),
        hostnames=tuple(sorted({normalize_hostname(h) for h in hosts})),
        contracts=tuple(contracts),
        label_id=str(row.get("label_id")) if row.get("label_id") else None,
    )


@lru_cache(maxsize=1)
def builtin_references() -> tuple[PlatformLabel, ...]:
    data = json.loads(_CONTRACT.read_text(encoding="utf-8"))
    out = []
    for ref in data["references"]:
        out.append(PlatformLabel(
            platform_id=normalize_id(ref["platform_id"]),
            display_name=ref["display_name"],
            category=ref["category"],
            group=ref["group"],
            source="registry",
            aliases=tuple(normalize_id(a) for a in ref.get("aliases", [])),
            hostnames=tuple(normalize_hostname(h) for h in ref.get("hostnames", [])),
        ))
    return tuple(out)


def registry_stats() -> dict[str, int]:
    refs = builtin_references()
    ids = {r.platform_id for r in refs}
    return {
        "references": len(refs),
        "display_names": len({r.display_name for r in refs}),
        "categories": len({r.category for r in refs}),
        "id_keys": len(ids | {a for r in refs for a in r.aliases}),
        "hostnames": len({h for r in refs for h in r.hostnames}),
        "contracts": sum(len(r.contracts) for r in refs),
    }


@dataclass
class Match:
    status: Literal["known", "unknown", "ambiguous"]
    key_type: str
    key: str
    platform: Optional[dict[str, Any]] = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "status": self.status, "key_type": self.key_type, "key": self.key,
            "sources": self.sources,
        }
        if self.platform is not None:
            out["platform"] = self.platform
        if self.candidates:
            out["candidates"] = self.candidates
        return out


class TradingPlatformCatalog:
    """Exact index over the label sources one workspace may read."""

    def __init__(self, labels: Iterable[PlatformLabel]) -> None:
        self._labels = list(labels)
        self._by_key: dict[tuple[str, str], list[PlatformLabel]] = {}
        for label in self._labels:
            for key in self._keys(label):
                self._by_key.setdefault(key, []).append(label)

    @classmethod
    def for_sources(
        cls,
        *,
        tenant_registry: Iterable[PlatformLabel] = (),
        tenant_dune: Iterable[PlatformLabel] = (),
        olympus_dune: Iterable[PlatformLabel] = (),
    ) -> "TradingPlatformCatalog":
        return cls([*builtin_references(), *tenant_registry, *tenant_dune, *olympus_dune])

    @staticmethod
    def _keys(label: PlatformLabel) -> Iterable[tuple[str, str]]:
        yield ("id", label.platform_id)
        for alias in label.aliases:
            yield ("id", alias)
        for host in label.hostnames:
            yield ("hostname", host)
        for chain_id, address in label.contracts:
            yield ("contract", f"{chain_id}:{address}")

    def _resolve(self, key_type: str, key: str) -> Match:
        hits = self._by_key.get((key_type, key), [])
        if not hits:
            return Match(status="unknown", key_type=key_type, key=key)
        by_platform: dict[str, list[PlatformLabel]] = {}
        for hit in hits:
            by_platform.setdefault(hit.platform_id, []).append(hit)
        sources = sorted({h.source for h in hits}, key=LABEL_SOURCES.index)
        if len(by_platform) == 1:
            labels = next(iter(by_platform.values()))
            primary = min(labels, key=lambda lbl: LABEL_SOURCES.index(lbl.source))
            return Match(status="known", key_type=key_type, key=key,
                         platform=primary.to_dict(), sources=sources)
        candidates = [
            {**min(v, key=lambda lbl: LABEL_SOURCES.index(lbl.source)).to_dict(),
             "sources": sorted({x.source for x in v}, key=LABEL_SOURCES.index)}
            for _, v in sorted(by_platform.items())
        ]
        return Match(status="ambiguous", key_type=key_type, key=key,
                     candidates=candidates, sources=sources)

    def classify(self, step: dict[str, Any]) -> Match:
        """Resolve one step named by exactly one of ID, hostname or contract."""
        has_id = bool(step.get("platform_id"))
        has_host = bool(step.get("hostname"))
        has_contract = bool(step.get("contract_address"))
        if has_id + has_host + has_contract != 1:
            raise LabelError("step_requires_exactly_one_key")
        if has_id:
            return self._resolve("id", normalize_id(step["platform_id"]))
        if has_host:
            return self._resolve("hostname", normalize_hostname(step["hostname"]))
        chain_id = normalize_chain(step.get("chain_id"))
        return self._resolve("contract", f"{chain_id}:{normalize_address(chain_id, step['contract_address'])}")

    def classify_route(self, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not steps:
            raise LabelError("route_requires_steps")
        if len(steps) > MAX_ROUTE_STEPS:
            raise LabelError("route_too_long")
        out = []
        for order, step in enumerate(steps):
            role = step.get("role") or "other"
            if role not in ROUTE_ROLES:
                raise LabelError("route_role_invalid")
            out.append({"order": order, "role": role, **self.classify(step).to_dict()})
        return out

    def search(self, q: str = "", *, limit: int = 50) -> list[dict[str, Any]]:
        needle = q.strip().lower()
        seen: dict[tuple[str, str], dict[str, Any]] = {}
        for label in self._labels:
            hay = " ".join([label.platform_id, label.display_name.lower(), label.category,
                            *label.aliases, *label.hostnames])
            if needle and needle not in hay:
                continue
            seen.setdefault((label.source, label.platform_id), label.to_dict())
        rows = sorted(seen.values(), key=lambda r: (r["display_name"].lower(), LABEL_SOURCES.index(r["source"])))
        return rows[: max(1, min(limit, 200))]

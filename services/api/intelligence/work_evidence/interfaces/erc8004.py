"""ERC-8004 (trustless agents) → external identity references and source-qualified signals.

A registration names an agent in an on-chain identity registry; Aether keeps it
as an external reference (``erc8004:<chain>:<registry>:<agent id>``), not as an
identity it owns. Reputation feedback is a signal qualified by its source (the
reputation registry and each client that gave feedback); Aether reports counts
and the mean as given and never turns them into its own score. Validation
responses are kept as claims of the validator that made them.
"""
from __future__ import annotations

from typing import Any, Mapping

_ADDR_CHARS = set("0123456789abcdefABCDEFx")


def _address(value: Any, field: str) -> str:
    text = str(value or "")
    if not (text.startswith("0x") and len(text) == 42 and set(text) <= _ADDR_CHARS):
        raise ValueError(f"{field} must be a 0x address")
    return text.lower()


def map_registration(reg: Mapping[str, Any]) -> dict[str, Any]:
    chain_id = int(reg["chainId"])
    registry = _address(reg.get("identityRegistry") or reg.get("registry"), "identityRegistry")
    agent_id = str(reg["agentId"])
    endpoints = [str(e.get("name")) for e in reg.get("endpoints") or [] if isinstance(e, Mapping) and e.get("name")]
    return {"ref": f"erc8004:eip155:{chain_id}:{registry}:{agent_id}", "chain": f"eip155:{chain_id}",
            "registry": registry, "agent_id": agent_id,
            "owner": _address(reg["owner"], "owner") if reg.get("owner") else None,
            "name": reg.get("name"), "endpoints": sorted(endpoints), "kind": "external_identity_reference",
            "grade": "declared"}


def map_feedback(chain: str, registry: str, agent_id: str, rows: list[Mapping[str, Any]], *,
                 identity_registry: str | None = None) -> dict[str, Any]:
    """Feedback from ``registry`` (the reputation registry) about the agent ``identity_registry`` names.

    The agent reference is the identity registration's (``erc8004:<chain>:<identity registry>:<id>``),
    so feedback joins the agent it is about; the reputation registry stays in ``source``.
    """
    by_client: dict[str, list[int]] = {}
    for row in rows:
        score = int(row["score"])
        if not 0 <= score <= 100:
            raise ValueError("feedback score must be 0-100")
        by_client.setdefault(_address(row["client"], "client"), []).append(score)
    scores = [s for v in by_client.values() for s in v]
    return {"source": f"erc8004:{chain}:{registry}", "agent_ref": f"erc8004:{chain}:{identity_registry or registry}:{agent_id}",
            "kind": "source_qualified_signal", "feedback_count": len(scores), "clients": len(by_client),
            "mean_score_as_reported": round(sum(scores) / len(scores), 2) if scores else None,
            "aether_score": None, "grade": "provider_reported"}


def map_record(payload: Mapping[str, Any], *, include_content: bool = False) -> dict[str, Any]:
    reg = payload.get("registration")
    if not isinstance(reg, Mapping):
        raise ValueError("expected registration")
    identity = map_registration(reg)
    signal = None
    if isinstance(payload.get("feedback"), list):
        registry = _address(payload.get("reputationRegistry"), "reputationRegistry")
        signal = map_feedback(identity["chain"], registry, identity["agent_id"], payload["feedback"],
                              identity_registry=identity["registry"])
    validations = [{"validator": _address(v["validator"], "validator"), "response": int(v["response"]),
                    "kind": "validator_claim"} for v in payload.get("validations") or [] if isinstance(v, Mapping)]
    return {"identity": identity, "reputation": signal, "validations": validations}


__all__ = ["map_feedback", "map_record", "map_registration"]

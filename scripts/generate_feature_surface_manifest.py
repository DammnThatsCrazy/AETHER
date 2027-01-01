#!/usr/bin/env python3
"""Generate and validate the Kyber feature-surface manifest.

The manifest maps every tenant-visible Aether surface to its Kyber Tenant Mirror
counterpart. It is **derived from the Aether router**, not hand-written, because
a hand-written coverage list rots the moment someone adds a route — and a
coverage gate that silently stops covering things is worse than no gate.

``--check`` is the CI mode. It fails when:

1. a route exists in ``apps/aether-web/src/app/router.tsx`` with no manifest
   entry — a new tenant surface must be classified, one way or the other;
2. a manifest entry names a route that no longer exists — stale coverage;
3. an entry is ``tenant_parity_required`` with no ``kyber_mirror_route``;
4. an entry is exempt from parity with no ``parity_exception_reason``. Opting a
   surface out is allowed; opting out silently is not.

What the flag means: ``tenant_parity_required`` says the mirror must return
byte-identical ``tenantVisible`` data for the same tenant, query and contract
version. If Kyber recomputes a number differently, an operator investigating a
tenant is debugging a different system than the tenant is running, which defeats
the point of having a mirror at all.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
AETHER_ROUTER = ROOT / "apps" / "aether-web" / "src" / "app" / "router.tsx"
MANIFEST = ROOT / "packages" / "shared" / "contracts" / "kyber-feature-surface-manifest.json"

_ROUTE_RE = re.compile(r'<Route\s+path="([^"]+)"')

#: Identifiers a surface needs as mirror query parameters, because a store read has
#: no answer without them. `SURFACE_READ_PARAMS` must agree; the parity gate checks.
MIRROR_PARAMS: dict[str, list[str]] = {
    "/relationships": ["entity_id"],
    "/relationships/:entityId": ["entity_id"],
    "/syndicates/:syndicateId": ["syndicate_id"],
    "/journeys/:profileId": ["profile_id"],
    "/episodes/:profileId/:episodeId": ["profile_id", "episode_id"],
    "/communications/:campaignId/:messageId": ["campaign_id", "message_id"],
}

#: Surfaces with no operator mirror, and the reason. Every entry is a deliberate
#: decision that a Kyber operator has nothing to gain from seeing the tenant's
#: exact view — pre-auth pages, the tenant's own account/settings shell, or a
#: surface whose operator equivalent lives elsewhere in Kyber.
NON_SURFACE: dict[str, str] = {
    "/callback": "pre-authentication OIDC landing",
    "/login": "pre-authentication",
    "/signin": "pre-authentication (website-matching sign-in entry; same class as /login)",
    "/derivatives/oauth/return": (
        "OAuth redirect landing that completes the tenant's own venue link and "
        "renders no tenant data; the linked accounts surface under /derivatives"
    ),
    "/signup": "pre-authentication tenant creation",
    "/legal/data-retention": "static legal copy, no tenant data",
    "/": "redirect only",
    "/onboarding": "tenant self-setup wizard; no operator equivalent",
    "/activation": "tenant self-serve activation wizard; no operator mirror (same class as /onboarding)",
    "/activate": "tenant self-serve guided activation wizard (WS-3 intent-driven goals-to-plan); same class as /activation and /onboarding",
    "/activation/guided": "detailed view of the tenant self-serve activation wizard; same class as /activation",
    "/onboarding/implementation": (
        "the tenant's view of its operator implementation checklist; operators "
        "manage the plan itself in Kyber, so there is no tenant mirror (same class as /onboarding)"
    ),
    "/home": (
        "workspace landing that composes reads owned by other surfaces (tenant "
        "readiness, analytics summary, tenant integrations, campaigns); it holds "
        "no data of its own, so parity is carried by those surfaces' entries"
    ),
    "/identity/activation": (
        "tenant identity-activation dashboard (setup status for the tenant's own "
        "identity features); same class as /activation and /onboarding, so no "
        "operator mirror"
    ),
    "/identity/reviews": (
        "tenant identity review queue: its actions approve or reject merge "
        "decisions, and operators must not mutate those from a read-only mirror; "
        "operator review runs through the admin identity review-queue API"
    ),
    "/me": "the caller's own account; an operator's own account is /v1/kyber/me",
    "/agent-city": (
        "a made-up company of the demo data, development only; it holds no "
        "tenant's records, so there is nothing for an operator to mirror"
    ),
    "/choice360/:decisionRef": (
        "one agent decision, development only: either from a session that only the "
        "person who imported it may read, or from stored agent facts that are not "
        "projected into the tenant graph and have no tenant-mirror reader (same "
        "class as /agents/:agentId)"
    ),
    "/case-files": (
        "sealed agent decisions, development only; each opening is logged for the "
        "workspace that owns the file, and there is no tenant-mirror reader"
    ),
    "/case-files/:fileRef": (
        "one sealed agent decision, development only; only the workspace's admin may "
        "show it to anybody outside, so operators get no mirror of it"
    ),
    "/shared-case/:releaseRef": (
        "a sealed agent decision that another workspace shows to one named person; "
        "nobody else may open it, operators included"
    ),
    "/imports/agent-sessions": (
        "a person's own imported agent sessions; the API returns them only to the "
        "signed-in person who imported them, not to the rest of the tenant, so "
        "there is nothing an operator may mirror"
    ),
    "/settings": "tenant self-configuration; operators must not mutate it from a mirror",
    "/settings/notifications": "tenant self-configuration",
    "/settings/data-exchange": "tenant self-configuration (Settings → Data Exchange)",
    "/settings/integrations": (
        "tenant self-configuration of external integrations (Settings → "
        "Integrations); operator connection ops live in their own provider-connection plane"
    ),
    "/settings/integrations/connectors": (
        "tenant self-configuration (connector browser under Settings → Integrations); "
        "same class as /settings/integrations"
    ),
    "/settings/notification-preferences": (
        "tenant self-configuration (notification quiet-hours / timezone / severity)"
    ),
    "/settings/agents": (
        "tenant self-configuration (connect the tenant's own AI agents from the "
        "generated agent catalog); operator agent access is reviewed in the "
        "Agent Interface and audit ledger, not a tenant mirror"
    ),
    "/settings/sdk-fleet": (
        "tenant's own SDK fleet (installed packages / versions / activity); "
        "operator equivalent is per-tenant SDK telemetry, not a tenant mirror"
    ),
    "/settings/webhooks": (
        "tenant self-configuration (own outbound delivery endpoints); "
        "operator webhook delivery ops are separately governed"
    ),
    "/notifications": (
        "tenant's own notification inbox is self-scoped attention data not "
        "projected into the tenant graph; operator signals have their own ops "
        "exception queue (services/api/governance/kyber/ops/exceptions)"
    ),
    "/billing": "tenant billing portal; operator view is /v1/kyber/revops",
    "/usage-plan": "tenant plan self-service; operator view is /v1/kyber/revops",
    "/security": "tenant's own security settings; operator plane is /security/*",
    "/audit-exports": (
        "tenant-initiated export UI; operator exports are capability-gated separately"
    ),
    "/users/:profileId/journey": (
        "profile-scoped journey data is not projected into the tenant graph; "
        "Kyber uses its separately authorized measurement journey operations"
    ),
    "/agents/:agentId": (
        "tenant-scoped Agent 360 detail has no exact Kyber Tenant Mirror route; "
        "keep operator access on separately governed APIs until an owner defines "
        "the tenant-visible parity contract"
    ),
    "/compare": (
        "comparison definitions and runs are not projected into the tenant graph; "
        "operator comparison parity is not implemented"
    ),
    "/derivatives/propagation": (
        "propagation runs are tenant-requested computations kept in the saved "
        "propagation run store, not projected into the tenant graph; there is no "
        "tenant-mirror store reader for them, so it is not a byte-parity Tenant "
        "Mirror surface (same class as /compare)"
    ),
    "/patterns": (
        "Kyber operators work a tenant's surfaced patterns on the dedicated operator "
        "page (/intelligence/patterns with a tenant_id query, backed by "
        "/v1/kyber/patterns/*), which adds the operator's own what's-new state, "
        "curation and review history; there is no tenant-mirror store reader for the "
        "pattern store, so it is not a byte-parity Tenant Mirror surface."
    ),
    "/ai-visibility": (
        "AI visibility (WO-16) is the tenant's own measurement of answer engines: "
        "question sets, probe runs, answers, site checks and drafted fixes live in "
        "the ai_visibility_* stores, not in the tenant graph; there is no "
        "tenant-mirror store reader for them and no operator page yet, so it is not "
        "a byte-parity Tenant Mirror surface (same class as /compare)"
    ),
    "/settings/integrations/financial-accounts": (
        "Financial accounts is the tenant's own read-only account connections and their keys "
        "(financial_connections and the credential store), not tenant graph data; the reports they bring in "
        "appear on the existing graph surfaces, and operators never see a tenant's keys "
        "(same class as /settings/integrations)"
    ),
    "/settings/integrations/trading-platforms": (
        "Trading platforms (WO-18, ADR-015) is the tenant's own label sources (registry, private Dune "
        "label queries, granted Olympus Labs labels) and trading observation coverage; they live in the "
        "trading_* and platform label stores, not in the tenant graph; there is no tenant-mirror store "
        "reader for them and no operator page yet, so it is not a byte-parity Tenant Mirror surface "
        "(same class as /compare)"
    ),
    "/agent-economics": (
        "Agent economics (WO-17, ADR-014) is worked out on each read from the tenant's own reported records in "
        "work_evidence_economic_records, not from the tenant graph; Kyber sees only counts and codes on the "
        "agent telemetry page, so it is not a byte-parity Tenant Mirror surface (same class as /compare)"
    ),
    "/work-evidence": (
        "Case Evidence (WO-17, ADR-014) is the tenant's own record of agent work on payment exceptions: "
        "cases, observed grants, attempts, verdicts, costs and disclosures live in the work_evidence_* "
        "stores, not in the tenant graph; there is no tenant-mirror store reader for them and no operator "
        "page yet, so it is not a byte-parity Tenant Mirror surface (same class as /compare)"
    ),
    "/agents/:agentId": (
        "Agent 360 combines a tenant-scoped profile with deployment run evidence "
        "and a public marketplace snapshot; that composite view has no tenant "
        "graph mirror contract. Kyber agent investigation uses the separately "
        "authorized agentic-observability surface until a matching resolver and "
        "byte-parity proof exist"
    ),
    "/agent-work": (
        "Agent work lookup reads agent execution facts and delegation records by exact reference; it is not "
        "projected into the tenant graph and has no tenant-mirror store reader, so it is not a byte-parity "
        "Tenant Mirror surface (same class as /executions/:actionId). Operators read it through the same "
        "agent:manage API, audited as agents.work.read for the CLI and MCP"
    ),
    "/executions/:actionId": (
        "Execution explain (Workstream E) assembles one agent action from the "
        "agent_execution, ai_invocation and ai_client_observations stores plus "
        "installation, agent config and delegation records; that composite "
        "evidence is not projected into the tenant graph and has no tenant-mirror "
        "store reader, so it is not a byte-parity Tenant Mirror surface (same "
        "class as /agents/:agentId). Operators read it through the same "
        "read-permission API, which is capability-audited as executions.explain.read"
    ),
}

MANIFEST_COMMENT = (
    "Canonical map of every tenant-visible Aether surface to its Kyber Tenant "
    "Mirror counterpart. Generated from apps/aether-web/src/app/router.tsx by "
    "scripts/generate_feature_surface_manifest.py — edit the generator or the "
    "exception reasons, never the entries by hand. "
    "tenant_parity_required=true means the mirror MUST return byte-identical "
    "tenantVisible data for the same tenant, query and contract version; the "
    "operator is otherwise debugging a different system than the tenant runs. "
    "Only 'tenantVisible' participates in the parity digest; operatorDiagnostics "
    "is additive and never alters a tenant-visible value."
)


def aether_routes() -> list[str]:
    if not AETHER_ROUTER.exists():
        raise SystemExit(f"FAIL — Aether router not found at {AETHER_ROUTER}")
    return [r for r in _ROUTE_RE.findall(AETHER_ROUTER.read_text()) if r != "*"]


def _feature_id(path: str) -> str:
    return path.strip("/").replace("/", "-").replace(":", "") or "root"


def build_entry(path: str) -> dict[str, Any]:
    feature_id = _feature_id(path)
    if path in NON_SURFACE:
        return {
            "feature_id": feature_id,
            "aether_route": path,
            "tenant_parity_required": False,
            "parity_exception_reason": NON_SURFACE[path],
            "kyber_mirror_route": None,
            "minimum_disclosure": "D0",
        }
    entry: dict[str, Any] = {
        "feature_id": feature_id,
        "aether_route": path,
        "tenant_parity_required": True,
        "parity_exception_reason": None,
        "kyber_mirror_route": f"/tenants/:tenantId/mirror/{path.strip('/') or 'overview'}",
        "minimum_disclosure": "D3",
        "backend_capability": "kyber.tenant.mirror.read",
        "operator_augmentations": [
            "quality", "lineage", "policy", "health", "recomputeOptions",
        ],
    }
    if path in MIRROR_PARAMS:
        entry["mirror_params"] = MIRROR_PARAMS[path]
    return entry


def build_manifest() -> dict[str, Any]:
    return {
        "_comment": MANIFEST_COMMENT,
        "schemaVersion": "1.0.0",
        "surfaces": [build_entry(p) for p in aether_routes()],
    }


def check() -> int:
    if not MANIFEST.exists():
        print(f"FAIL — manifest missing: {MANIFEST.relative_to(ROOT)}")
        print("  fix: python scripts/generate_feature_surface_manifest.py --write")
        return 1

    manifest = json.loads(MANIFEST.read_text())
    surfaces = manifest.get("surfaces", [])
    by_route = {s.get("aether_route"): s for s in surfaces}
    routes = set(aether_routes())
    failures: list[str] = []

    for route in sorted(routes - set(by_route)):
        failures.append(
            f"Aether route {route!r} has no manifest entry — classify it as "
            f"parity-required or add a parity_exception_reason"
        )
    for route in sorted(set(by_route) - routes):
        failures.append(
            f"manifest entry {route!r} names a route that no longer exists — "
            f"stale coverage, remove it"
        )
    for surface in surfaces:
        route = surface.get("aether_route")
        if surface.get("tenant_parity_required"):
            if not surface.get("kyber_mirror_route"):
                failures.append(f"{route}: parity required but no kyber_mirror_route")
            if not surface.get("backend_capability"):
                failures.append(f"{route}: parity required but no backend_capability")
        elif not surface.get("parity_exception_reason"):
            failures.append(
                f"{route}: exempt from parity with no parity_exception_reason — "
                f"opting a surface out is allowed, doing it silently is not"
            )

    required = sum(1 for s in surfaces if s.get("tenant_parity_required"))
    print("=" * 70)
    print("  Kyber feature-surface manifest")
    print("=" * 70)
    print(f"  Aether routes: {len(routes)}   surfaces: {len(surfaces)}   "
          f"parity-required: {required}   exempt: {len(surfaces) - required}")
    print("-" * 70)
    if failures:
        print(f"  RESULT: FAIL — {len(failures)} problem(s)\n")
        for failure in failures:
            print(f"    ✗ {failure}")
        print("\n  Regenerate with: python scripts/generate_feature_surface_manifest.py --write")
        print("=" * 70)
        return 1
    print("  RESULT: PASS — every Aether surface is classified")
    print("=" * 70)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the manifest")
    args = parser.parse_args()
    if args.write:
        MANIFEST.write_text(json.dumps(build_manifest(), indent=2) + "\n")
        print(f"wrote {MANIFEST.relative_to(ROOT)}")
        return 0
    return check()


if __name__ == "__main__":
    raise SystemExit(main())

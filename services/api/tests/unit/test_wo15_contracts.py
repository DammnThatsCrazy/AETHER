"""WO-15 contracts: the Python bindings agree with the shared JSON contracts and enforce their rules."""
from __future__ import annotations

import base64
import json
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from shared.agent_communication import contracts as C
from shared.tenant_surfaces import contracts as S

ROOT = pathlib.Path(__file__).resolve().parents[4]
SURFACE_JSON = json.loads((ROOT / "packages/shared/contracts/tenant-surface-registry.json").read_text())
COMM_JSON = json.loads((ROOT / "packages/shared/contracts/agent-communication-vocabulary.json").read_text())
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
DIGEST = "a" * 64


# ── the bindings match the JSON contracts ────────────────────────────────


def test_tenant_surface_binding_matches_its_contract():
    assert SURFACE_JSON["contractVersion"] == S.CONTRACT_VERSION
    assert SURFACE_JSON["featureFlag"] == S.FEATURE_FLAG
    assert SURFACE_JSON["surface"]["idField"] == S.ID_FIELD
    assert SURFACE_JSON["surface"]["idPattern"] == S.ID_PATTERN.pattern
    assert tuple(SURFACE_JSON["surface"]["kinds"]) == S.KINDS
    assert tuple(SURFACE_JSON["surface"]["environments"]) == S.ENVIRONMENTS
    assert tuple(SURFACE_JSON["surface"]["registrationStates"]) == S.REGISTRATION_STATES
    assert tuple(SURFACE_JSON["surface"]["identifierTypes"]) == S.IDENTIFIER_TYPES
    assert tuple(SURFACE_JSON["assignment"]["statuses"]) == S.ASSIGNMENT_STATUSES
    assert tuple(SURFACE_JSON["assignment"]["rulePrecedence"]) == S.RULE_PRECEDENCE
    assert tuple(SURFACE_JSON["identityOutcomes"]) == S.IDENTITY_OUTCOMES
    assert tuple(SURFACE_JSON["policy"]["operations"]) == S.POLICY_OPERATIONS
    assert tuple(SURFACE_JSON["policy"]["results"]) == S.POLICY_RESULTS
    assert SURFACE_JSON["policy"]["defaultResult"] == "blocked"
    assert tuple(SURFACE_JSON["decisionLedgerFields"]) == S.DECISION_LEDGER_FIELDS
    assert SURFACE_JSON["bindings"]["python"]["path"] == "services/api/shared/tenant_surfaces/contracts.py"


def test_agent_communication_binding_matches_its_contract():
    obs = COMM_JSON["observation"]
    assert COMM_JSON["contractVersion"] == C.CONTRACT_VERSION
    assert COMM_JSON["featureFlag"] == C.FEATURE_FLAG
    assert COMM_JSON["permission"] == {"payload": C.PAYLOAD_PERMISSION, "metadata": C.METADATA_PERMISSION}
    assert tuple(obs["fields"]) == C.OBSERVATION_FIELDS
    assert set(obs["fields"]) <= set(C.CommunicationObservation.__dataclass_fields__)
    assert tuple(obs["recipientScopes"]) == C.RECIPIENT_SCOPES
    assert tuple(obs["channels"]) == C.CHANNELS
    assert tuple(obs["transports"]) == C.TRANSPORTS
    assert tuple(obs["payloadKinds"]) == C.PAYLOAD_KINDS
    assert tuple(obs["decodeStates"]) == C.DECODE_STATES
    assert tuple(obs["opaqueReasons"]) == C.OPAQUE_REASONS
    assert tuple(obs["declaredSources"]) == C.DECLARED_SOURCES
    assert tuple(COMM_JSON["rendering"]["layers"]) == C.RENDERING_LAYERS
    assert tuple(COMM_JSON["rendering"]["decoders"]) == C.DECODERS
    assert tuple(COMM_JSON["rendering"]["interpretationMethods"]) == C.INTERPRETATION_METHODS
    assert tuple(COMM_JSON["fingerprint"]["fields"]) == C.FINGERPRINT_FIELDS
    assert tuple(COMM_JSON["fingerprint"]["shapes"]) == C.FINGERPRINT_SHAPES
    assert tuple(COMM_JSON["contact"]["activity"]) == C.CONTACT_ACTIVITY
    assert tuple(COMM_JSON["contact"]["authority"]) == C.CONTACT_AUTHORITY
    assert tuple(COMM_JSON["contact"]["coverage"]) == C.CONTACT_COVERAGE
    assert tuple(COMM_JSON["swarm"]["bases"]) == C.SWARM_BASES
    assert tuple(COMM_JSON["swarm"]["inferenceSignals"]) == C.SWARM_INFERENCE_SIGNALS
    assert tuple(COMM_JSON["reviewVerdicts"]) == C.REVIEW_VERDICTS
    assert tuple((t["tier"], t["maxAgentsPerRun"], t["maxMessagesPerRun"])
                 for t in COMM_JSON["scaleTiers"]) == C.SCALE_TIERS


# ── tenant surfaces ──────────────────────────────────────────────────────


def _ident(kind, value, start=T0, end=None):
    return S.SurfaceIdentifier(kind, value, start, end)


def _surface(sid, *identifiers, state="confirmed", env="live", tenant="t1", kind="web_storefront"):
    return S.TenantSurface(tenant, sid, sid.upper(), kind, env, state, identifiers)


US = _surface("ts_us", _ident("provider_source_account", "northstar-us.myshopify.com"),
              _ident("page_host", "shop.example.com"))
EU = _surface("ts_eu", _ident("provider_source_account", "northstar-eu.myshopify.com"),
              _ident("page_host", "eu.example.com"))
APP = _surface("ts_app", _ident("app_id", "com.example.northstar"), kind="mobile_app")


def test_identifiers_are_normalized_for_matching():
    assert _ident("page_host", "HTTPS://Shop.Example.com:443/cart?x=1").value == "shop.example.com"
    assert _ident("provider_source_account", "https://Northstar-US.myshopify.com/").value == \
        "northstar-us.myshopify.com"
    with pytest.raises(S.TenantSurfaceError):
        _ident("request_origin", "x")
    with pytest.raises(S.TenantSurfaceError):
        S.SurfaceIdentifier("app_id", "a", datetime(2026, 1, 1))


@pytest.mark.parametrize("kwargs, message", [
    ({"tenant_surface_id": "surface_us"}, "tenant_surface_id"),
    ({"kind": "docs_site"}, "kind"),
    ({"environment": "staging"}, "environment"),
    ({"state": "merged"}, "merged_into"),
])
def test_a_surface_entry_must_follow_the_contract(kwargs, message):
    base = {"tenant_id": "t1", "tenant_surface_id": "ts_shop", "display_name": "Shop",
            "kind": "web_storefront", "environment": "live"}
    with pytest.raises(S.TenantSurfaceError, match=message):
        S.TenantSurface(**{**base, **kwargs})


def test_registry_rejects_double_claims_and_foreign_claims():
    assert S.validate_registry("t1", [US, EU, APP]) == []
    clash = _surface("ts_us2", _ident("page_host", "shop.example.com"))
    errors = S.validate_registry("t1", [US, clash], foreign_claims=[("app_id", "com.example.northstar")])
    assert any("also claimed by ts_us" in e for e in errors)
    assert any("another tenant" in e for e in S.validate_registry(
        "t1", [APP], foreign_claims=[("app_id", "com.example.northstar")]))
    # Non-overlapping effective dates hand an identifier from one surface to another.
    old = _surface("ts_old", _ident("page_host", "shop.example.com", T0, T0 + timedelta(days=1)))
    new = _surface("ts_new", _ident("page_host", "shop.example.com", T0 + timedelta(days=1)))
    assert S.validate_registry("t1", [old, new]) == []


def test_assignment_follows_identifier_precedence():
    at = T0 + timedelta(hours=1)
    # Provider source account outranks the page host even when they disagree.
    picked = S.assign_tenant_surface([US, EU], {"page_host": "shop.example.com",
                                               "provider_source_account": "northstar-eu.myshopify.com"},
                                     at=at, mapping_version="m1")
    assert picked.as_context() == {"id": "ts_eu", "status": "resolved", "rule": "provider_source_account",
                                   "mapping_version": "m1"}
    assert S.assign_tenant_surface([US, EU], {}, at=at, mapping_version="m1").status == "unknown"
    assert S.assign_tenant_surface([US], {"page_host": "other.example.org"}, at=at,
                                   mapping_version="m1").status == "unresolved"
    proposed = _surface("ts_docs", _ident("page_host", "docs.example.com"), state="proposed")
    assert S.assign_tenant_surface([proposed], {"page_host": "docs.example.com"}, at=at,
                                   mapping_version="m1").status == "proposed"


def test_overlapping_surfaces_conflict_and_other_environments_never_match():
    at = T0 + timedelta(hours=1)
    twin = _surface("ts_twin", _ident("page_host", "shop.example.com"))
    conflict = S.assign_tenant_surface([US, twin], {"page_host": "shop.example.com"}, at=at, mapping_version="m1")
    assert conflict.status == "conflicting" and conflict.id is None
    assert conflict.candidates == ("ts_twin", "ts_us")
    test_us = _surface("ts_us_test", _ident("page_host", "shop.example.com"), env="test")
    assert S.assign_tenant_surface([test_us], {"page_host": "shop.example.com"}, at=at,
                                   mapping_version="m1", environment="live").status == "unresolved"


def test_cross_surface_policy_is_explicit_per_pair_and_operation():
    third = _surface("ts_docs", _ident("page_host", "docs.example.com"))
    policy = S.CrossSurfacePolicy("t1", "p1", {("ts_us", "ts_eu"): {"identity_link", "journey"},
                                               ("ts_eu", "ts_docs"): {"identity_link"}})
    assert S.cross_surface_allowed(policy, EU, US, "identity_link") == "allowed"
    assert S.cross_surface_allowed(policy, US, EU, "export") == "blocked"
    assert S.cross_surface_allowed(policy, US, third, "identity_link") == "blocked"  # never transitive
    assert S.cross_surface_allowed(policy, US, US, "export") == "allowed"
    test_eu = _surface("ts_eu", env="test")
    assert S.cross_surface_allowed(policy, US, test_eu, "identity_link") == "blocked"
    foreign = _surface("ts_eu", tenant="t2")
    assert S.cross_surface_allowed(policy, US, foreign, "identity_link") == "blocked"
    with pytest.raises(S.TenantSurfaceError):
        S.CrossSurfacePolicy("t1", "p1", {("ts_us", "ts_eu"): {"merge_everything"}})


# ── agent communication ─────────────────────────────────────────────────


def _obs(**overrides):
    base = {"tenant_id": "t1", "observation_id": "o1", "occurred_at": T0, "sender": "agent:root",
            "recipients": ("agent:sub-1",), "channel": "direct_message", "transport": "a2a",
            "payload_kind": "natural_language", "decode_state": "decoded"}
    return C.CommunicationObservation(**{**base, **overrides})


def test_opaque_is_always_a_reason():
    assert _obs(decode_state="opaque", payload_kind="vector",
                opaque_reason="vector_without_decoder").opaque_reason == "vector_without_decoder"
    with pytest.raises(C.CommunicationContractError, match="opaque_reason"):
        _obs(decode_state="opaque", payload_kind="vector")
    with pytest.raises(C.CommunicationContractError, match="no opaque_reason"):
        _obs(opaque_reason="encrypted")


@pytest.mark.parametrize("overrides, message", [
    ({"recipients": ("a", "b")}, "exactly one recipient"),
    ({"recipient_scope": "group", "recipients": ("a",)}, "at least two"),
    ({"channel": "telepathy"}, "channel"),
    ({"payload_digest": "ABC"}, "sha256"),
    ({"declared_model": "model-x"}, "declared_source"),
    ({"channel": "shared_resource"}, "resource_ref"),
    ({"language": "ja"}, "language_confidence"),
    ({"language": "ja", "language_confidence": 0.9, "payload_kind": "vector",
      "decode_state": "opaque", "opaque_reason": "vector_without_decoder"}, "visible natural-language"),
    ({"occurred_at": datetime(2026, 12, 1)}, "timezone-aware"),
])
def test_communication_observation_rules(overrides, message):
    with pytest.raises(C.CommunicationContractError, match=message):
        _obs(**overrides)


def test_shared_resource_and_broadcast_and_declarations():
    write = _obs(channel="shared_resource", resource_ref="mem://plan", resource_revision="r7",
                 recipient_scope="broadcast", recipients=())
    assert write.resource_revision == "r7"
    assert _obs(declared_model="m", declared_source="runtime_self_report").declaration_claim_state == \
        "reported_unverified"
    assert _obs(declared_runtime="r", declared_source="signed_runtime_metadata").declaration_claim_state == \
        "observed"
    assert _obs(language="zh-Hans", language_confidence=0.8, tenant_surface_id="ts_app").language == "zh-Hans"


def test_layers_stay_labelled_and_never_merge():
    interpretation = C.Interpretation("o1", "behavioural_correlation", "v1",
                                      "preceded a refund in 38 of 40 swarms", 0.6, ("obs-2",), 40)
    assert interpretation.layer == "interpretation"
    with pytest.raises(C.CommunicationContractError, match="evidence ref"):
        C.Interpretation("o1", "structural_cluster", "v1", "s", 0.5, (), 0)
    with pytest.raises(C.CommunicationContractError):
        C.Interpretation("o1", "structural_cluster", "v1", "s", 0.5, ("e",), 1, layer="decoded_content")
    translation = C.Translation("o1", DIGEST, "en", "translation_model", "runtime-2026-12")
    assert translation.layer == "decoded_content" and translation.cache_key == (DIGEST, "en")


def test_structural_fingerprint_is_content_free_and_clusters_identical_payloads():
    a = C.structural_fingerprint(b'{"k": [1, 2]}')
    b = C.structural_fingerprint(b'{"k": [1, 2]}')
    assert a == b and a.shape == "json_object" and a.length_bytes == 13
    assert C.structural_fingerprint(b"[0.12, -0.5, 3]").shape == "numeric_array"
    assert C.structural_fingerprint(base64.b64encode(b"\x00\xff" * 20)).shape == "base64_like"
    assert C.structural_fingerprint(b"deadbeefcafebabe0011").shape == "hex_like"
    assert C.structural_fingerprint(b"\xff\xfe\x00").shape == "binary"
    assert C.structural_fingerprint(b"") == C.StructuralFingerprint("empty", 0, 0.0, C.structural_fingerprint(b"").recurrence_hash)
    assert 0 <= C.structural_fingerprint(bytes(range(256))).entropy_bits_per_byte == 8.0


def test_contact_and_swarm_claims_need_evidence():
    assert C.ContactAssessment("contact_observed", "unknown", "recipient_outside_coverage").authority == "unknown"
    with pytest.raises(C.CommunicationContractError, match="roster"):
        C.ContactAssessment("contact_observed", "unknown", "covered", off_roster=True)
    assert C.SwarmClaim("declared_tree", ("a", "b")).basis == "declared_tree"
    with pytest.raises(C.CommunicationContractError, match="labelled"):
        C.SwarmClaim("inferred", ("a", "b"), ("timing",))
    inferred = C.SwarmClaim("inferred", ("a", "b"), ("timing", "payload_cluster"),
                            C.Interpretation("o1", "swarm_inference", "v1", "likely one swarm", 0.4, ("e1",), 3))
    assert inferred.basis == "inferred"
    assert C.scale_tier("growth") == (1_000, 100_000)

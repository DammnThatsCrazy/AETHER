"""Contract-level runtime proof for every product 360 and declared subject."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from graph.operational_intelligence.models import EvidenceRef  # noqa: E402
from identity.account360_provider import (  # noqa: E402
    Account360Provider,
    AccountIdentityRead,
)
from identity.identity.identity360_provider import (  # noqa: E402
    Identity360Result,
    Identity360Slot,
)
from shared.intelligence_projections.contracts import (  # noqa: E402
    Experience360FrameRequest,
    Experience360PolicyEvaluation,
    Experience360PolicyDisposition,
    ProjectionResult,
    ProjectionSection,
    ProjectionSubject,
)
from shared.intelligence_projections.frame_runtime import (  # noqa: E402
    build_experience360_frame,
)
from shared.intelligence_projections.routes import (  # noqa: E402
    Experience360FrameBody,
    post_experience360_frame,
    _explain_frame,
)
from shared.intelligence_projections.generated_registry import (  # noqa: E402
    INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
    PRODUCT_360_SURFACE_DEFINITIONS,
)


TENANT_ID = "tenant-360-matrix"
GENERATED_AT = "2026-10-18T12:00:00Z"
ACCOUNT_EVIDENCE = EvidenceRef(
    id="matrix-account-entity",
    type="entity",
    source="entity_registry",
    observedAt=GENERATED_AT,
)


class _AllowedPolicy:
    def __init__(self, events: list[tuple[str, str, str]]) -> None:
        self.events = events

    async def evaluate(self, request: Experience360FrameRequest) -> Experience360PolicyEvaluation:
        self.events.append(("policy", request.surfaceId, request.subject.kind))
        return Experience360PolicyEvaluation(
            surfaceId=request.surfaceId,
            tenantId=request.tenantId,
            evaluatedAt=GENERATED_AT,
            frameDisposition=Experience360PolicyDisposition(state="allowed"),
        )


class _EmptyProjectionRuntime:
    """Return a known empty result for each explicitly requested projection section."""

    def __init__(self, events: list[tuple[str, str, str]]) -> None:
        self.events = events
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []

    async def execute_projection(self, request, **_kwargs) -> ProjectionResult:
        section_ids = tuple(sorted(request.includeSections or []))
        self.calls.append((request.projectionId, request.subject.kind, section_ids))
        self.events.append(("projection", request.projectionId, request.subject.kind))
        return ProjectionResult(
            projectionId=request.projectionId,
            tenantId=request.tenantId,
            contractVersion=INTELLIGENCE_PROJECTIONS_CONTRACT_VERSION,
            sections=[ProjectionSection(id=section_id, state="empty") for section_id in section_ids],
            claims=[],
            dependencyState=[],
            generatedAt=GENERATED_AT,
            asOf=None,
            degradedReasons=[],
        )


class _AccountSource:
    def __init__(self, events: list[tuple[str, str, str]]) -> None:
        self.events = events

    async def canonical_entity(self, tenant_id: str, entity_id: str) -> AccountIdentityRead:
        self.events.append(("account_identity", tenant_id, entity_id))
        return AccountIdentityRead("resolved", evidence_refs=(ACCOUNT_EVIDENCE,))


class _IdentityReader:
    def __init__(self, events: list[tuple[str, str, str]]) -> None:
        self.events = events

    async def read(
        self,
        tenant_id: str,
        subject_kind: str,
        subject_id: str,
        *,
        requested_slot_ids: set[str],
        policy_decisions,
    ) -> Identity360Result:
        self.events.append(("identity_read", subject_kind, subject_id))
        return Identity360Result(
            tenant_id=tenant_id,
            subject_kind=subject_kind,
            subject_id=subject_id,
            state="available",
            slots=tuple(
                Identity360Slot(id=slot_id, state="empty", content={})
                for slot_id in sorted(requested_slot_ids)
            ),
            generated_at=GENERATED_AT,
        )


def _expected_projection_sections(
    surface: dict[str, Any], subject_kind: str
) -> dict[str, tuple[str, ...]]:
    sections: dict[str, set[str]] = {}
    for slot in surface["domainSlots"]:
        for binding in slot.get("projectionBindings", []):
            if subject_kind not in binding.get("subjectKinds", []):
                continue
            sections.setdefault(binding["projectionId"], set()).update(
                binding.get("sectionIds", [])
            )
    return {projection_id: tuple(sorted(section_ids)) for projection_id, section_ids in sections.items()}


@pytest.mark.asyncio
async def test_every_product_surface_and_subject_runs_only_its_declared_provider_paths() -> None:
    """Exercise policy → provider selection → composition across the 18-surface matrix."""

    direct_identity_slots = {
        slot_id
        for binding in PRODUCT_360_SURFACE_DEFINITIONS["identity360"]["directProviderBindings"]
        for slot_id in binding["domainSlotIds"]
    }
    direct_account_slots = {
        slot_id
        for binding in PRODUCT_360_SURFACE_DEFINITIONS["account360"]["directProviderBindings"]
        for slot_id in binding["domainSlotIds"]
    }
    checked_cases = 0

    for surface_id, surface in PRODUCT_360_SURFACE_DEFINITIONS.items():
        for subject_kind in surface["subjectKinds"]:
            checked_cases += 1
            events: list[tuple[str, str, str]] = []
            runtime = _EmptyProjectionRuntime(events)
            request = Experience360FrameRequest(
                surfaceId=surface_id,
                tenantId=TENANT_ID,
                subject=ProjectionSubject(
                    kind=subject_kind,
                    id=f"{surface_id}-{subject_kind}-subject",
                ),
                includeEvidence=True,
            )

            kwargs: dict[str, Any] = {}
            if surface_id == "account360":
                kwargs["account360_provider"] = Account360Provider(
                    source=_AccountSource(events)
                )
            if surface_id == "identity360":
                kwargs["identity360_provider"] = _IdentityReader(events)

            frame = await build_experience360_frame(
                request,
                policy_evaluator=_AllowedPolicy(events),
                projection_runtime=runtime,
                generated_at=GENERATED_AT,
                **kwargs,
            )

            assert frame.surfaceId == surface_id
            assert frame.tenantId == TENANT_ID
            assert frame.subject == request.subject
            assert frame.ownsCanonicalTruth is False
            assert {slot.id for slot in frame.slots} == {
                slot["id"] for slot in surface["domainSlots"]
            }
            assert events and events[0] == ("policy", surface_id, subject_kind)

            actual_calls = {
                projection_id: section_ids
                for projection_id, _kind, section_ids in runtime.calls
            }
            assert actual_calls == _expected_projection_sections(surface, subject_kind)
            assert all(call_kind == subject_kind for _, call_kind, _ in runtime.calls)
            expected_slots = {
                slot["id"]: slot
                for slot in surface["domainSlots"]
            }
            for slot in frame.slots:
                # The generic projection path returns a known empty result. A slot
                # with no applicable projection is explicitly unknown; Identity360's
                # direct reader supplies the source-aligned identity slots.
                has_compatible_binding = any(
                    subject_kind in binding.get("subjectKinds", [])
                    for binding in expected_slots[slot.id].get("projectionBindings", [])
                )
                direct_identity_applies = (
                    surface_id == "identity360" and slot.id in direct_identity_slots
                )
                direct_account_applies = (
                    surface_id == "account360"
                    and subject_kind == "entity"
                    and slot.id in direct_account_slots
                )
                if not has_compatible_binding and not direct_identity_applies and not direct_account_applies:
                    # The slot does not apply to this subject kind: published
                    # as not_applicable (do not retry), never as missing data.
                    assert slot.state == "not_applicable", (
                        surface_id,
                        subject_kind,
                        slot.id,
                        slot.reasonCodes,
                    )
                    assert (
                        "projection_binding_subject_kind_unsupported" in slot.reasonCodes
                        or "projection_result_missing" in slot.reasonCodes
                        or "slot_provider_not_connected" in slot.reasonCodes
                    )
                assert slot.state in {
                    "empty",
                    "not_applicable",
                    "unknown",
                    "degraded",
                    "unavailable",
                    "missing",
                    "suppressed",
                }

    assert checked_cases > len(PRODUCT_360_SURFACE_DEFINITIONS)


@pytest.mark.asyncio
async def test_mounted_frame_route_enforces_tenant_policy_and_composes_every_surface(monkeypatch) -> None:
    """Exercise the authenticated HTTP boundary for all current surfaces/subjects."""
    from types import SimpleNamespace

    from config.settings import settings

    # Choice 360 has its own flag, off by default.
    monkeypatch.setattr(settings, "choice360", SimpleNamespace(enabled=True))

    checked_cases = 0
    for surface_id, surface in PRODUCT_360_SURFACE_DEFINITIONS.items():
        for subject_kind in surface["subjectKinds"]:
            checked_cases += 1
            events: list[tuple[str, str, str]] = []
            runtime = _EmptyProjectionRuntime(events)
            app_state = type(
                "Experience360TestState",
                (),
                {
                    "experience360_policy_evaluator": _AllowedPolicy(events),
                    "experience360_projection_runtime": runtime,
                },
            )()
            if surface_id == "account360":
                app_state.experience360_account360_provider = Account360Provider(
                    source=_AccountSource(events)
                )
            if surface_id == "identity360":
                app_state.experience360_identity360_provider = _IdentityReader(events)

            tenant = type(
                "AuthenticatedTenant",
                (),
                {
                    "tenant_id": TENANT_ID,
                    "require_permission": lambda _self, _permission: None,
                },
            )()
            request = type(
                "Experience360Request",
                (),
                {
                    "state": type("RequestState", (), {"tenant": tenant})(),
                    "app": type("App", (), {"state": app_state})(),
                },
            )()
            body = Experience360FrameBody(
                surfaceId=surface_id,
                subject={"kind": subject_kind, "id": f"{surface_id}-{subject_kind}-subject"},
            )

            response = await post_experience360_frame(body, request)

            assert response["surfaceId"] == surface_id
            assert response["tenantId"] == TENANT_ID
            assert response["subject"] == {
                "kind": subject_kind,
                "id": f"{surface_id}-{subject_kind}-subject",
            }
            assert response["ownsCanonicalTruth"] is False
            assert {slot["id"] for slot in response["slots"]} == {
                slot["id"] for slot in surface["domainSlots"]
            }
            assert events and events[0] == ("policy", surface_id, subject_kind)
            assert {
                projection_id: section_ids
                for projection_id, _kind, section_ids in runtime.calls
            } == _expected_projection_sections(surface, subject_kind)
            assert all(call_kind == subject_kind for _, call_kind, _ in runtime.calls)
            explanation = await post_experience360_frame(body, request, explain=True)
            assert explanation["tenantId"] == TENANT_ID and explanation["scope"]["surfaceId"] == surface_id
            assert [s["id"] for s in explanation["slots"]] == [s["id"] for s in response["slots"]]
            assert all("content" not in slot and "use" in slot for slot in explanation["slots"])

    assert checked_cases > len(PRODUCT_360_SURFACE_DEFINITIONS)


class _DeniedPolicy(_AllowedPolicy):
    """Denies the whole frame, or one slot of it."""

    def __init__(self, events, slot: str | None = None) -> None:
        super().__init__(events)
        self.slot = slot

    async def evaluate(self, request: Experience360FrameRequest) -> Experience360PolicyEvaluation:
        allowed = await super().evaluate(request)
        denied = Experience360PolicyDisposition(state="denied")
        if self.slot is None:
            return allowed.model_copy(update={"frameDisposition": denied})
        return allowed.model_copy(update={"slotDispositions": {self.slot: denied}})


class _FullProjectionRuntime(_EmptyProjectionRuntime):
    """Every section holds something that a denied caller must not see."""

    async def execute_projection(self, request, **kwargs) -> ProjectionResult:
        result = await super().execute_projection(request, **kwargs)
        return result.model_copy(update={"sections": [
            section.model_copy(update={"state": "available", "content": {"secret": "hidden-principal", "count": 7}}) for section in result.sections]})


async def _frame(surface_id: str, subject_kind: str, policy, runtime, events):
    kwargs: dict[str, Any] = {}
    if surface_id == "account360":
        kwargs["account360_provider"] = Account360Provider(source=_AccountSource(events))
    if surface_id == "identity360":
        kwargs["identity360_provider"] = _IdentityReader(events)
    return await build_experience360_frame(
        Experience360FrameRequest(surfaceId=surface_id, tenantId=TENANT_ID, includeEvidence=True,
                                  subject=ProjectionSubject(kind=subject_kind, id="the-subject")),
        policy_evaluator=policy, projection_runtime=runtime, generated_at=GENERATED_AT, **kwargs)


_EVERY = [(surface_id, kind) for surface_id, surface in PRODUCT_360_SURFACE_DEFINITIONS.items() for kind in surface["subjectKinds"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("surface_id, subject_kind", _EVERY)
async def test_a_denied_caller_reads_nothing_on_any_surface_and_learns_nothing_from_it(surface_id, subject_kind) -> None:
    events: list[tuple[str, str, str]] = []
    runtime = _FullProjectionRuntime(events)
    frame = await _frame(surface_id, subject_kind, _DeniedPolicy(events), runtime, events)
    assert runtime.calls == [] and events == [("policy", surface_id, subject_kind)]        # refused before anything was read
    assert "hidden-principal" not in frame.model_dump_json() and '"count":7' not in frame.model_dump_json()
    assert not [slot.id for slot in frame.slots if slot.content or slot.evidenceRefs]
    explanation = _explain_frame(frame, Experience360FrameBody(surfaceId=surface_id, subject=frame.subject))
    assert all(s["use"] == "do_not_use" and "evidence" not in s and "sources" not in s
               for s in explanation["slots"])


@pytest.mark.asyncio
@pytest.mark.parametrize("surface_id, subject_kind", _EVERY)
async def test_one_denied_slot_is_never_read_and_every_other_slot_stays_the_same(surface_id, subject_kind) -> None:
    sections = _expected_projection_sections(PRODUCT_360_SURFACE_DEFINITIONS[surface_id], subject_kind)

    async def read(slot):
        events: list[tuple[str, str, str]] = []
        policy = _DeniedPolicy(events, slot) if slot else _AllowedPolicy(events)
        runtime = _FullProjectionRuntime(events)
        frame = await _frame(surface_id, subject_kind, policy, runtime, events)
        return {s.id: s for s in frame.slots}, {(p, section) for p, _, asked in runtime.calls for section in asked}

    whole, _ = await read(None)
    for slot in PRODUCT_360_SURFACE_DEFINITIONS[surface_id]["domainSlots"]:
        bound = {(b["projectionId"], section) for b in slot.get("projectionBindings", []) if subject_kind in b.get("subjectKinds", [])
                 for section in b.get("sectionIds", [])}
        if not bound:
            continue
        elsewhere = {(b["projectionId"], section) for other in PRODUCT_360_SURFACE_DEFINITIONS[surface_id]["domainSlots"] if other is not slot
                     for b in other.get("projectionBindings", []) if subject_kind in b.get("subjectKinds", []) for section in b.get("sectionIds", [])}
        frame, asked = await read(slot["id"])
        assert "hidden-principal" not in frame[slot["id"]].model_dump_json(), slot["id"]
        assert not (bound - elsewhere) & asked, slot["id"]
        assert {k: v.state for k, v in frame.items() if k != slot["id"]} == {k: v.state for k, v in whole.items() if k != slot["id"]}
    if not sections and any(s.content for s in whole.values()):
        assert surface_id == "identity360"
        assert all(not s.content or set(s.content) == {"identityAuthorityRead"} for s in whole.values())


def _risk_slot(slot):
    return ("risk" in slot["id"] or any("risk" in ref for ref in slot.get("canonicalAuthorityRefs", []))
            or any(b["projectionId"] == "risk360" for b in slot.get("projectionBindings", [])))


class _RevisionRuntime(_EmptyProjectionRuntime):
    """Feed the current publication through each catalog binding, including shared sections."""

    def __init__(self, events, slots, row, signals):
        super().__init__(events)
        self.slots, self.row, self.signals = slots, row, signals

    async def execute_projection(self, request, **kwargs):
        from shared.measurement.context import projection_context

        result = await super().execute_projection(request, **kwargs)
        assert projection_context(request).context_hash() == self.row["context_hash"]
        from shared.intelligence_projections.contracts import ClaimEnvelope

        for section in result.sections:
            section.state = "available"
            section.slotContents = {
                slot["id"]: {"publication": self.row["id"], "rate": self.row["value"],
                             "signals": self.signals if _risk_slot(slot) else []}
                for slot in self.slots if any(
                    b["projectionId"] == request.projectionId and section.id in b["sectionIds"]
                    and request.subject.kind in b["subjectKinds"] for b in slot.get("projectionBindings", []))
            }
        for sid in sorted({sid for section in result.sections for sid in section.slotContents}):
            result.claims.append(ClaimEnvelope(
                id=f"{request.projectionId}.{sid}", subject=request.subject, domainSlotIds=[sid],
                kind="observation", claimState="observed", claims=["Published rate"],
                evidenceRefs=[EvidenceRef(type="model_output", id=self.row["id"], source="measurement_results")]))
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize("surface_id,kind", _EVERY)
async def test_revised_publication_and_signal_withdrawal(surface_id, kind, monkeypatch):
    """Exercise actual publication ordering and governed composition with local provider inputs."""
    from intelligence.risk360.fanout import assess_principal, signals_from_assessment
    from repositories.measurement_results_repo import MeasurementResultsRepository
    from shared.measurement.compute import record_rate
    from shared.measurement.context import projection_context

    async def local():
        return None

    repo = MeasurementResultsRepository()
    monkeypatch.setattr(repo, "_backend", local)
    request = Experience360FrameRequest(surfaceId=surface_id, tenantId=TENANT_ID,
                                        subject=ProjectionSubject(kind=kind, id="the-subject"))
    scope = projection_context(request)
    slots = PRODUCT_360_SURFACE_DEFINITIONS[surface_id]["domainSlots"]

    async def publish(at, successes, event_at):
        return await record_rate(repo, scope, metric_name="conversion_rate", numerator=successes,
                                 denominator=100, restatement_reason="updated source snapshot",
                                 lineage={"source_revision_at": at, "event_at": event_at})

    original = await publish("2026-10-17T10:00:00Z", 0, "2026-10-17T09:00:00Z")
    late = await publish("2026-10-17T11:00:00Z", 10, "2026-10-16T09:00:00Z")
    assert late["value"] == 0.1 and original["id"] != late["id"]
    summary = {"tenant_id": TENANT_ID, "principal_entity_id": request.subject.id,
               "activity": {"agent_count": 10, "event_count": 100, "denied_event_count": 10}}
    signal, = signals_from_assessment(summary, assess_principal(summary), subject_kind=kind)

    async def compose(row, denied=False):
        events = []
        policy = _DeniedPolicy(events) if denied else _AllowedPolicy(events)
        signals = signals_from_assessment(summary, assess_principal(summary), subject_kind=kind)
        runtime = _RevisionRuntime(events, slots, row, [s.model_dump(mode="json") for s in signals])

        class Identity(_IdentityReader):
            async def read(self, *args, **kwargs):
                from dataclasses import replace
                result = await super().read(*args, **kwargs)
                return replace(result, slots=tuple(replace(s, state="available", evidence_refs=(ACCOUNT_EVIDENCE,), content={"publication": row["id"]})
                                                   for s in result.slots))

        class Account(_AccountSource):
            async def canonical_entity(self, tenant_id, entity_id):
                return AccountIdentityRead("resolved", entity_type="organization",
                                           evidence_refs=(ACCOUNT_EVIDENCE.model_copy(update={"id": entity_id}),))

        account = None
        if surface_id == "account360":
            from tests.unit.test_account360_provider import _RiskProvider, _risk_result
            risk = _risk_result(tenant_id=TENANT_ID, subject=request.subject, risk_id=row["id"])
            risk.sections[0].content["assessment"]["signals"] = [s.signal_id for s in signals]
            account = Account360Provider(source=Account(events), risk_provider=_RiskProvider(risk))
        return await build_experience360_frame(
            request, policy_evaluator=policy, projection_runtime=runtime, generated_at=GENERATED_AT,
            identity360_provider=Identity(events), account360_provider=account)

    visible = await compose(late)
    assert late["id"] in visible.model_dump_json()
    if surface_id == "account360":
        assert signal.signal_id in next(s for s in visible.slots if s.id == "risk").model_dump_json()
    for slot in visible.slots:
        definition = next(s for s in slots if s["id"] == slot.id)
        if any(kind in b["subjectKinds"] for b in definition.get("projectionBindings", [])):
            assert (signal.signal_id in slot.model_dump_json()) == _risk_slot(definition), slot.id
    hidden = (await compose(late, True)).model_dump_json()
    assert late["id"] not in hidden and signal.signal_id not in hidden

    fixed = await publish("2026-10-17T12:00:00Z", 1, "2026-10-16T09:00:00Z")
    assert fixed["value"] == 0.01
    for old in ["2026-10-17T11:00:00Z", "2026-10-17T14:00:00+02:00"]:
        assert (await publish(old, 10, "2026-10-16T09:00:00Z"))["id"] == fixed["id"]
    assert len(await repo.restatement_chain(TENANT_ID, fixed["id"])) == 3
    summary["activity"]["denied_event_count"] = 1
    corrected = (await compose(fixed)).model_dump_json()
    assert fixed["id"] in corrected and late["id"] not in corrected and signal.signal_id not in corrected


@pytest.mark.asyncio
@pytest.mark.parametrize("surface_id", ["identity360", "account360"])
@pytest.mark.parametrize("anchor", ["asOf", "validAt"])
async def test_historical_frames_never_read_current_direct_identity(surface_id, anchor):
    events = []
    request = Experience360FrameRequest(surfaceId=surface_id, tenantId=TENANT_ID,
                                        subject=ProjectionSubject(kind="entity", id="the-subject"),
                                        **{anchor: GENERATED_AT})
    frame = await build_experience360_frame(
        request, policy_evaluator=_AllowedPolicy(events), projection_runtime=_EmptyProjectionRuntime(events),
        generated_at=GENERATED_AT, identity360_provider=_IdentityReader(events),
        account360_provider=Account360Provider(source=_AccountSource(events)))
    assert not any(event[0] in ("account_identity", "identity_read") for event in events)
    assert "identityAuthorityRead" not in frame.model_dump_json()

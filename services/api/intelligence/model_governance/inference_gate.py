"""InferencePolicyGate (§3.9).

Every model inference records a ``serve_inference`` consent PolicyDecision via
the canonical ``consent_policy_engine`` (so it lands in the same audit ledger and
``/v1/audit`` export as all other consent decisions). When enforcement is active
(operator switch ``ML_INFERENCE_POLICY_ENFORCE`` or the model's registry
``fail_closed_required`` flag), a subject missing the required purpose is denied;
otherwise the gate is evidence-only so enabling it never breaks live inference.

Tenant data-boundary fences are always enforced: when the tenant has raised a
data category the model reads (``ModelEntry.inference_data_categories``) to a
fence that forbids ``model_inference`` (``electric`` or ``vault``), serving is
blocked whatever the enforcement switch says, because the raise is the
tenant's explicit instruction. When the model's categories are unknown
(undeclared, or the registry is unavailable) and the tenant has raised any
fence, serving is blocked, since the raise might cover what the model reads.
A fence store that cannot be read blocks serving too (fail closed).
"""
from __future__ import annotations

from typing import Iterable, Optional

from intelligence.model_governance import policy
from intelligence.model_governance.contracts import InferenceGateResult
from governance.policy.engine import consent_policy_engine


class InferencePolicyGate:
    def __init__(self, engine=consent_policy_engine) -> None:
        self._engine = engine

    async def evaluate(
        self,
        *,
        tenant_id: Optional[str],
        actor_id: str,
        model_id: str,
        granted_purposes: Iterable[str] = (),
        subject_ref: Optional[str] = None,
        required_purposes: Optional[Iterable[str]] = None,
        enforce: Optional[bool] = None,
        consent_snapshot_id: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> InferenceGateResult:
        required = (
            list(required_purposes)
            if required_purposes is not None
            else list(policy.serving_required_purposes(model_id))
        )
        enforced = policy.inference_enforcement(model_id, override=enforce)

        if required_purposes is None and not required:
            # Fail closed: a model unknown to the registry, or one that
            # declares no inference purposes, may not serve. Record a single
            # auditable evidence decision, then deny.
            decision = await self._engine.decide(
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="serve_inference",
                resource_type="ml_model",
                resource_id=model_id,
                subject_ref=subject_ref,
                purpose=None,
                granted_purposes=set(granted_purposes or []),
                consent_snapshot_id=consent_snapshot_id,
                consent_policy_version=policy.consent_policy_version(),
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return InferenceGateResult(
                model_id=model_id,
                allowed=False,
                blocked=True,
                enforced=True,
                reason="inference_denied:no_declared_inference_purposes",
                policy_decision_id=decision.policy_decision_id if decision else None,
                required_purposes=[],
                missing_purposes=[],
                decision=decision,
            )

        # Record one evidence decision per required purpose (or a single
        # no-purpose evidence record when the caller explicitly overrides the
        # scope to be empty). The engine persists serve_inference decisions
        # unconditionally.
        decision = None
        missing: list[str] = []
        granted = set(granted_purposes or [])
        for purpose in required or [None]:
            decision = await self._engine.decide(
                tenant_id=tenant_id,
                actor_id=actor_id,
                action="serve_inference",
                resource_type="ml_model",
                resource_id=model_id,
                subject_ref=subject_ref,
                purpose=purpose,
                granted_purposes=granted,
                consent_snapshot_id=consent_snapshot_id,
                consent_policy_version=policy.consent_policy_version(),
                ip_address=ip_address,
                user_agent=user_agent,
            )
            if not decision.allowed:
                missing.extend(decision.missing_purposes)

        missing = sorted(set(missing))
        categories, fence_denials = await inference_fence_denials(tenant_id, model_id)
        consent_ok = not missing
        allowed = consent_ok and not fence_denials
        if fence_denials:
            blocked = True
            reason = fence_denial_reason(fence_denials)
        else:
            blocked = enforced and not consent_ok
            reason = (
                f"inference_denied:missing_consent:{','.join(missing)}"
                if blocked else None
            )
        return InferenceGateResult(
            model_id=model_id,
            allowed=allowed,
            blocked=blocked,
            enforced=enforced,
            reason=reason,
            policy_decision_id=decision.policy_decision_id if decision else None,
            required_purposes=required,
            missing_purposes=missing,
            data_categories=list(categories),
            fence_denials=fence_denials,
            decision=decision,
        )


async def inference_fence_denials(
    tenant_id: Optional[str], model_id: Optional[str], *, use: str = "model_inference",
) -> tuple[tuple[str, ...], dict[str, str]]:
    """(categories the model reads, {category: reason} for those fenced off).

    ``model_id=None`` means every model (the union of their declarations).
    ``use`` is ``model_inference`` for serving and ``feature_generation`` for
    the feature store.

    ``{"*": reason}`` when the model's categories are unknown while the tenant
    has raised a fence, or when the tenant's fence store cannot be read.
    """
    if not tenant_id:
        return (), {}
    from governance.policy.fences import fence_resolver

    categories = (
        policy.inference_data_categories(model_id)
        if model_id else policy.all_inference_data_categories()
    )
    if categories is None:
        try:
            raised = await fence_resolver.has_raises(tenant_id)
        except Exception:  # noqa: BLE001 - an unreadable fence store fails closed
            return (), {"*": "fence_unavailable"}
        return (), ({"*": "fence_categories_unknown"} if raised else {})
    if not categories:
        return categories, {}

    blocks = await fence_resolver.raised_blocks(
        tenant_id=tenant_id, use=use, data_categories=categories,
    )
    if any(v.reason == "fence_unavailable" for v in blocks.values()):
        return categories, {"*": "fence_unavailable"}
    return categories, {cat: v.reason for cat, v in blocks.items() if v.reason}


def fence_denial_reason(fence_denials: dict[str, str]) -> str:
    return "inference_denied:" + ",".join(
        f"{why}:{cat}" if cat != "*" else why for cat, why in sorted(fence_denials.items())
    )


inference_policy_gate = InferencePolicyGate()

"""Tenant data-boundary fences for the semantic plane (``feature_generation``).

Classifying an observation, or writing a memory, card or embedding, derives
features from a subject's data. A tenant that raised the subject's data
category to a fence forbidding ``feature_generation`` (electric or vault) has
said that must not happen.
"""
from __future__ import annotations

from typing import Iterable, Optional

#: Signal-use matrix data categories a semantic subject of this type draws on.
#: Types with no person-level category (products, creatives, services, offers,
#: features, other) map to none.
SUBJECT_TYPE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "person": ("deterministic_identity",),
    "profile": ("deterministic_identity", "pseudonymous"),
    "account": ("account",),
    "wallet": ("wallet",),
    "agent": ("agent",),
    "organization": ("organization",),
    "campaign": ("attribution",),
}


def subject_categories(subject_types: Iterable) -> set[str]:
    cats: set[str] = set()
    for subject_type in subject_types:
        value = getattr(subject_type, "value", subject_type)
        cats.update(SUBJECT_TYPE_CATEGORIES.get(str(value), ()))
    return cats


async def feature_fence_reason(tenant_id: str, subject_types: Optional[Iterable]) -> Optional[str]:
    """Why feature generation over these subject types is fenced off, or ``None``.

    ``subject_types=None`` means they could not be resolved: then any tenant
    raise fences the work off (``fence_categories_unknown``). An unreadable
    fence store gives ``fence_unavailable`` (fail closed).
    """
    from governance.policy.fences import fence_resolver

    try:
        if subject_types is None:
            return "fence_categories_unknown" if await fence_resolver.has_raises(tenant_id) else None
        blocks = await fence_resolver.raised_blocks(
            tenant_id=tenant_id, use="feature_generation",
            data_categories=subject_categories(subject_types),
        )
    except Exception:  # noqa: BLE001 - an unreadable fence store fails closed
        return "fence_unavailable"
    if any(v.reason == "fence_unavailable" for v in blocks.values()):
        return "fence_unavailable"
    if not blocks:
        return None
    cat, verdict = sorted(blocks.items())[0]
    return f"{verdict.reason}:{cat}"

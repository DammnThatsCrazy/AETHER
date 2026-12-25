"""Who saw or acted on one post, and which version of it they met.

An interaction belongs to a post only when it names that post on the same platform. Shared words, a follower
count, a wallet or a device never make somebody a reader. A quote or a reply is a post of its own: what
happens to it is not counted here. A post that its author deleted is withdrawn, with everything on it.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Optional, Sequence

from repositories.repos import instant_sort_key
from shared.temporal.instant import try_parse_instant

READ_LIMIT = 2000
DIRECT = ("view", "click", "like", "reaction", "comment", "reply", "share", "repost", "quote", "mention")
_LINKS = ("link_ref", "referral_id", "creative_ref")


def _text(value: Any) -> Optional[str]:
    return None if value is None else value.isoformat() if hasattr(value, "isoformat") else str(value)


def _payload(row: Mapping[str, Any]) -> Mapping[str, Any]:
    kept = row.get("payload")
    if isinstance(kept, str):
        import json

        try:
            kept = json.loads(kept)
        except ValueError:
            kept = None
    kept = kept if isinstance(kept, Mapping) else {}
    inner = kept.get("properties")
    return inner if isinstance(inner, Mapping) else kept


def _since(row: Mapping[str, Any]) -> Any:
    return row.get("edited_at") or row.get("published_at") or row.get("occurred_at")


def versions_of(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every version of a post in order. Two reports of the same version are one."""
    kept: dict[Any, dict[str, Any]] = {}
    for row in sorted((r for r in rows if not r.get("deleted_at")), key=lambda r: (instant_sort_key(_since(r)), str(r.get("fact_id")))):
        key = (_text(_since(row)), row.get("content_hash"))
        kept.setdefault(key, {
            "since": _text(_since(row)), "hash": row.get("content_hash"), "campaign": row.get("campaign_ref"),
            "creative": _payload(row).get("creative_ref"), "evidence": row.get("source_event_id")})
    return [{"version": n, **version} for n, version in enumerate(kept.values(), 1)]


def version_met(interaction: Mapping[str, Any], versions: Sequence[Mapping[str, Any]]) -> tuple[Optional[int], str]:
    """The version an interaction met, and how that is known: ``stated``, ``by_time``, or why it is not."""
    stated = _payload(interaction).get("content_hash")
    if stated:
        same = [v["version"] for v in versions if v["hash"] == stated]
        return (same[-1], "stated") if same else (None, "stated_version_not_on_record")
    at, _ = try_parse_instant(_text(interaction.get("occurred_at")) or "")
    if at is None:
        return None, "time_not_known"
    before = []
    for version in versions:
        since, _ = try_parse_instant(version["since"] or "")
        if since is None:
            return None, "version_time_not_known"
        if since <= at:
            before.append(version["version"])
    return (before[-1], "by_time") if before else (None, "before_the_first_known_version")


def describe(content: Sequence[Mapping[str, Any]], interactions: Sequence[Mapping[str, Any]], *,
             derived: Sequence[Mapping[str, Any]] = (), audience: Sequence[Mapping[str, Any]] = (), partial: bool = False) -> dict[str, Any]:
    """``content``: every report of one post. ``derived``: posts that quote or answer it. ``audience``: follower counts."""
    newest = max(content, key=lambda r: instant_sort_key(r.get("occurred_at")))
    ref = {"content": newest["content_id"], "platform": newest.get("provider_identity")}
    deleted = [_text(r["deleted_at"]) for r in content if r.get("deleted_at")]
    if deleted:
        return {**ref, "state": "withdrawn", "deleted_at": min(deleted)}
    versions, seen, people = versions_of(content), {}, {}
    for row in sorted(interactions, key=lambda r: (instant_sort_key(r.get("occurred_at")), str(r.get("fact_id")))):
        kind = row.get("interaction_type")
        if kind not in DIRECT or row.get("interaction_id") in seen:
            continue
        version, how = version_met(row, versions)
        links = {name: _payload(row)[name] for name in _LINKS if _payload(row).get(name)}
        seen[row.get("interaction_id")] = {
            "kind": kind, "at": _text(row.get("occurred_at")), "version": version, "version_known": how,
            "campaign": row.get("campaign_ref"), **links, "evidence": row.get("source_event_id")}
        people.setdefault(kind, set()).add(row.get("actor_social_identity_ref"))
    counts = [{"at": _text(r.get("observed_at")), "followers": _text(r.get("value"))} for r in audience]
    return {
        **ref, "state": "available", "author": newest.get("author_social_identity_ref"), "parent": newest.get("parent_content_ref"),
        "root": newest.get("root_content_ref"), "versions": versions, "interactions": list(seen.values()),
        # Each account is one actor, however often it came back, and an account is not a verified person.
        "accounts": {"all": len(set().union(*people.values())) if people else 0, "by_kind": {k: len(v) for k, v in sorted(people.items())}},
        "times": dict(sorted(Counter(i["kind"] for i in seen.values()).items())),
        "derived": sorted({r["content_id"] for r in derived if not r.get("deleted_at")}),
        # How many could have seen it. Nobody in this number is known to have.
        "potential_audience": max(counts, key=lambda c: instant_sort_key(c["at"])) if counts else None,
        "partial": partial,
    }


async def content_evidence(tenant_id: str, content_id: str) -> Optional[dict[str, Any]]:
    """One post of one tenant by its full ID (``platform:post``), or None when there is no record of it."""
    from ingestion.silver.repositories.social_facts import (
        SocialContentFactsRepository,
        SocialInteractionFactsRepository,
        SocialMetricFactsRepository,
    )

    posts, actions = SocialContentFactsRepository(), SocialInteractionFactsRepository()
    content = await posts.find(tenant_id, "content_id", [content_id], limit=READ_LIMIT)
    if not content:
        return None
    if any(row.get("deleted_at") for row in content):
        return describe(content, [])
    platform = content[0].get("provider_identity")
    names = {content_id, *(row["provider_content_id"] for row in content)}

    def here(rows: Sequence[Mapping[str, Any]], field: str) -> list[Mapping[str, Any]]:
        return [r for r in rows if r.get(field) == content_id or r.get("provider_identity") == platform]

    found = await actions.find(tenant_id, "content_ref", names, limit=READ_LIMIT)
    derived = await posts.find(tenant_id, "parent_content_ref", names, limit=READ_LIMIT)
    authors = {str(row["author_social_identity_ref"]) for row in content}
    counts = await SocialMetricFactsRepository().find(tenant_id, "social_identity_ref", authors, limit=READ_LIMIT)
    return describe(
        content, here(found, "content_ref"), derived=here(derived, "parent_content_ref"),
        audience=[r for r in counts if r.get("metric_name") in ("followers", "follower_count", "followers_count")],
        partial=max(len(content), len(found), len(derived)) >= READ_LIMIT)


__all__ = ["content_evidence", "describe", "version_met", "versions_of"]

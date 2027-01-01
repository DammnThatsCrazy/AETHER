"""DSR erasure for domain-module stores (agentic observability, cross-domain
finance, RWA holders, agent correlation, intelligence findings, identity review).

These tables are created at runtime by repositories outside
``repositories/repos.py``. Each one is described declaratively by a
:class:`TableSpec`:

* ``match_fields``: record keys that name a subject directly. A row matches when
  a field's value (a scalar, or any member of a list) equals one of the subject's
  references exactly. Identity is never inferred, for example from a wallet
  address or an agent the subject happens to own.
* ``nested``: for aggregate records that name subjects anywhere inside them
  (hypotheses, result snapshots, raw provider payloads). Any exact reference
  anywhere in the record deletes the whole record, because what it says was
  derived with that subject.
* ``children``: rows of other tables that belong to a deleted row through a link
  field (a message belongs to its inbox, a fill to its order). They are deleted
  too, recursively.
* ``mentions``: for free-text records (assistant conversations). A row also
  matches when any text in it names a subject reference as a whole token, so
  "show me user-7" matches ``user-7`` but not ``user-77``.

Two legal-retention audit stores are not deleted: :data:`AUDIT_PSEUDONYM_SPECS`
replaces the subject's references in their person fields with a keyed,
tenant-scoped pseudonym (:func:`pseudonymize_component`), so the audit trail
keeps what happened and when without naming the person.

Every lookup and delete is tenant-scoped (``delete_for_tenant_where`` always
binds ``tenant_id``), and rows are read to exhaustion before anything is
deleted. Legal-retention tables (receipts, verdicts, compliance actions) are
never listed here. A legal hold on any table of a component, for any subject
reference, skips the whole component.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

_PAGE = 500


@dataclass(frozen=True)
class TableSpec:
    table: str
    #: Record keys holding this row's own id, tried in order (cascade source).
    id_fields: tuple[str, ...] = ()
    match_fields: tuple[str, ...] = ()
    nested: bool = False
    #: (child spec, link field on the child that holds this row's id).
    children: tuple[tuple["TableSpec", str], ...] = field(default=())
    #: Also match a whole-token mention of a subject ref in any text of the row.
    mentions: bool = False


def _repo(table: str) -> Any:
    from repositories.repos import BaseRepository

    return BaseRepository(table)


def _values(value: Any) -> Iterable[str]:
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            if item not in (None, "") and not isinstance(item, (dict, list)):
                yield str(item)
    elif value not in (None, "") and not isinstance(value, dict):
        yield str(value)


def _contains(value: Any, refs: frozenset[str]) -> bool:
    if isinstance(value, dict):
        return any(_contains(v, refs) for v in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_contains(v, refs) for v in value)
    return value is not None and str(value) in refs


# Characters that continue an identifier: a ref must not touch one before it.
# After it, separator punctuation (``.:@/-``) ends the mention unless more of
# an identifier follows, so "user-7." and "user-7:" name the subject while
# "user-77", "user-7.5" and "user-7:x" do not.
_ID_CHAR = r"[A-Za-z0-9_.:@/-]"
_ID_TAIL = r"[.:@/-]*[A-Za-z0-9_]"


def _mention_pattern(refs: frozenset[str]) -> Optional[re.Pattern[str]]:
    if not refs:
        return None
    alternatives = "|".join(re.escape(r) for r in sorted(refs, key=len, reverse=True))
    return re.compile(rf"(?<!{_ID_CHAR})(?:{alternatives})(?!{_ID_TAIL})")


def _mentions(value: Any, pattern: re.Pattern[str]) -> bool:
    if isinstance(value, dict):
        return any(_mentions(v, pattern) for v in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_mentions(v, pattern) for v in value)
    return isinstance(value, str) and pattern.search(value) is not None


async def _tenant_rows(table: str, tenant_id: str) -> list[dict]:
    repo = _repo(table)
    rows: list[dict] = []
    offset = 0
    while True:
        page = await repo.find_many(filters={"tenant_id": tenant_id}, limit=_PAGE, offset=offset)
        rows.extend(r for r in page if r.get("tenant_id") == tenant_id)
        if len(page) < _PAGE:
            return rows
        offset += _PAGE


def _row_ids(spec: TableSpec, row: dict) -> set[str]:
    return {str(row[f]) for f in spec.id_fields if row.get(f) not in (None, "")}


async def _erase_rows(spec: TableSpec, tenant_id: str, doomed: list[dict], counts: dict[str, int],
                      *, wanted: frozenset[str] = frozenset(), parent_ids: frozenset[str] = frozenset(),
                      link: Optional[str] = None) -> None:
    """Delete ``doomed`` rows of ``spec`` and cascade to their children.

    Rows are deleted by every exact route that applies, so a row whose own id
    was never stored in its data still goes: its id fields, the link field it
    was reached through as a child (values: the parent ids), and its scalar
    match fields (values: the subject refs it matched). Nested or list matches
    rely on the id fields.
    """
    if not doomed:
        return
    repo = _repo(spec.table)
    ids = set().union(*(_row_ids(spec, r) for r in doomed)) if spec.id_fields else set()
    routes: list[tuple[str, set[str]]] = [(f, ids) for f in spec.id_fields]
    if link:
        routes.append((link, {v for r in doomed for v in _values(r.get(link)) if v in parent_ids}))
    for name in spec.match_fields:
        routes.append((name, {str(r[name]) for r in doomed
                              if not isinstance(r.get(name), (list, tuple, dict))
                              and str(r.get(name)) in wanted}))
    deleted = 0
    for name, values in routes:
        deleted += await repo.delete_for_tenant_where(tenant_id, name, sorted(values))
    counts[spec.table] = counts.get(spec.table, 0) + deleted
    for child, child_link in spec.children:
        rows = await _tenant_rows(child.table, tenant_id)
        frozen = frozenset(ids)
        await _erase_rows(child, tenant_id,
                          [r for r in rows if any(v in frozen for v in _values(r.get(child_link)))],
                          counts, parent_ids=frozen, link=child_link)


async def erase_spec(spec: TableSpec, tenant_id: str, refs: Iterable[str],
                     counts: Optional[dict[str, int]] = None) -> dict[str, int]:
    """Erase the rows of ``spec`` naming any of ``refs`` (and their children)."""
    counts = {} if counts is None else counts
    wanted = frozenset(str(r) for r in refs if r)
    if not wanted:
        return counts
    rows = await _tenant_rows(spec.table, tenant_id)
    pattern = _mention_pattern(wanted) if spec.mentions else None
    doomed = [r for r in rows
              if (spec.nested and _contains(r, wanted))
              or (pattern is not None and _mentions(r, pattern))
              or any(v in wanted for name in spec.match_fields for v in _values(r.get(name)))]
    await _erase_rows(spec, tenant_id, doomed, counts, wanted=wanted)
    return counts


def tables_of(specs: Iterable[TableSpec]) -> list[str]:
    out: list[str] = []
    stack = list(specs)
    while stack:
        spec = stack.pop(0)
        if spec.table not in out:
            out.append(spec.table)
        stack.extend(child for child, _ in spec.children)
    return out


async def held_by(tenant_id: str, tables: Iterable[str], refs: Iterable[str]) -> Optional[dict]:
    """The first active legal hold covering any table for any subject ref."""
    from shared.storage.lifecycle import StorageLifecycle

    lifecycle = StorageLifecycle()
    for table in tables:
        for ref in sorted(refs):
            hold = await lifecycle.active_hold(tenant_id, table, ref)
            if hold is not None:
                return hold
    return None


# ── Specs ──────────────────────────────────────────────────────────────────────

# Agentic observability: an agent's inboxes, messages, attachments and extracted
# entities; its external and brokerage accounts with their budgets and
# portfolio snapshots; its x402 interactions with every lifecycle record; and
# trading observations naming it (WO-18).
_EXTRACTED = TableSpec("obs_extracted_entities", ("entity_obs_id",), ("value_ref",))
_ATTACHMENTS = TableSpec("obs_agent_attachments", ("attachment_obs_id",),
                         children=((_EXTRACTED, "attachment_obs_id"),))
_MESSAGES = TableSpec("obs_agent_messages", ("message_obs_id",), ("from_address", "to_addresses"),
                      children=((_ATTACHMENTS, "message_obs_id"), (_EXTRACTED, "message_obs_id")))
_X402_CHILDREN = tuple((TableSpec(t, (key,), match), "interaction_id") for t, key, match in (
    ("obs_x402_challenges", "challenge_obs_id", ()),
    ("obs_x402_requirements", "requirement_obs_id", ()),
    ("obs_x402_signatures", "signature_obs_id", ("signer_address",)),
    ("obs_x402_verifications", "verification_obs_id", ()),
    ("obs_x402_settlements_obs", "settlement_obs_id", ()),
    ("obs_x402_resource_access", "access_obs_id", ()),
))
AGENTIC_OBSERVABILITY_SPECS: tuple[TableSpec, ...] = (
    TableSpec("obs_agent_inboxes", ("inbox_obs_id",), ("agent_id", "email_address"),
              children=((_MESSAGES, "inbox_obs_id"),)),
    _MESSAGES,
    _EXTRACTED,
    TableSpec("obs_external_accounts", ("observation_id", "account_obs_id"), ("agent_id",),
              children=((TableSpec("obs_agent_budgets", ("budget_obs_id",)), "account_obs_id"),)),
    TableSpec("obs_external_brokerages", ("brokerage_obs_id",), ("agent_id",),
              children=((TableSpec("obs_portfolio_snapshots", ("portfolio_obs_id",)), "brokerage_obs_id"),)),
    TableSpec("obs_x402_interactions", ("interaction_id",), ("agent_id",), children=_X402_CHILDREN),
    # WO-18 reported trading: the subject as actor, principal or owner.
    TableSpec("trading_observations", ("observation_id",), ("actor_id", "principal_id", "owner_id")),
    *(child for child, _ in _X402_CHILDREN if child.match_fields),
)

# Cross-domain financial graph and RWA holdings: accounts owned by the subject
# and everything recorded against them; the subject's business events and
# identity links; and RWA holder records.
_CD_ORDERS = TableSpec("cd_orders", ("order_id",),
                       children=((TableSpec("cd_executions", ("execution_id",)), "order_id"),))
FINANCIAL_HOLDINGS_SPECS: tuple[TableSpec, ...] = (
    TableSpec("cd_accounts", ("account_id",), ("owner_entity_id",), children=(
        (TableSpec("cd_positions", ("position_id",)), "account_id"),
        (_CD_ORDERS, "account_id"),
        (TableSpec("cd_executions", ("execution_id",)), "account_id"),
        (TableSpec("cd_balances", ("account_id",)), "account_id"),
        (TableSpec("cd_cash_movements", ("movement_id",)), "account_id"),
    )),
    TableSpec("cd_business_events", (), ("entity_id",)),
    TableSpec("cd_identity_links", (), ("source_entity_id", "target_entity_id")),
    TableSpec("rwa_holders", (), ("entity_id",)),
    # Accounts Aether reads for the subject. The plane removes their stored keys first.
    TableSpec("financial_connections", ("id",), ("subject_id",)),
)

# Agent correlation: observations name actors and objects inside the stored
# observation; their correlation-key index rows and, for origin records, the
# full origin record go with them. An origin record that names the subject
# itself (a claimed user, an agent) goes even when its observation does not,
# and so does an origin account mapping to the subject, together with every
# origin record bound to the person through that mapping. Verdicts are
# legal-retention and stay.
AGENT_CORRELATION_SPECS: tuple[TableSpec, ...] = (
    TableSpec("agent_correlation_observations", ("observation_id",), nested=True,
              children=((TableSpec("agent_correlation_keys", ("observation_id",)), "observation_id"),
                        (TableSpec("agent_origin_records", ("record_id",)), "observation_id"))),
    TableSpec("agent_origin_records", ("record_id",), nested=True),
    TableSpec("agent_origin_account_mappings", ("mapping_ref",), ("principal_entity_id",),
              children=((TableSpec("agent_origin_records", ("record_id",)), "account_mapping_ref"),)),
)

# Agent communication: observations name the subject as sender, recipient or
# resolved canonical Agent anywhere in the stored row; each observation's
# captured body goes with it, and so does every cached translation any of
# them used (decoded content inherits the body's erasure).
AGENT_COMMUNICATION_SPECS: tuple[TableSpec, ...] = (
    TableSpec("agent_communication_observations", ("observation_id",), nested=True,
              children=((TableSpec("agent_communication_payloads", ("observation_id",)), "observation_id"),
                        (TableSpec("agent_communication_translations", ("translation_id",)), "observation_ids"),
                        (TableSpec("agent_communication_interpretations", ("interpretation_id",)), "lineage_refs"),
                        (TableSpec("agent_communication_analyses", ("analysis_run_id",)),
                         "cited_observation_ids"))),
)

# Imported agent sessions belong to the person who imported them. The record
# itself names nobody. Alerts drawn from them are private to the same person.
AGENT_SESSION_SPECS: tuple[TableSpec, ...] = (
    TableSpec("agent_session_records", ("id",), ("person_id",)),
    TableSpec("notification_inbox", ("id",), ("recipient_id",)),
)

# Intelligence findings about the subject.
# Feedback rows carry no key of their own; they hang off a recommendation and
# the outcome it produced.
_RECOMMENDATION_FEEDBACK = TableSpec("recommendation_feedback")
INTELLIGENCE_FINDINGS_SPECS: tuple[TableSpec, ...] = (
    TableSpec("risk_assessments", ("assessment_id",), ("subject_id",)),
    TableSpec("risk_signals", ("signal_id",), ("subject_id",)),
    TableSpec("recommendations", ("recommendation_id",), ("entity_id",),
              children=((_RECOMMENDATION_FEEDBACK, "recommendation_id"),)),
    TableSpec("outcome_observations", ("outcome_id",), ("entity_id",),
              children=((_RECOMMENDATION_FEEDBACK, "outcome_id"),)),
    TableSpec("fraud_hypotheses", ("hypothesis_id",), nested=True),
    TableSpec("fleet_hypotheses", ("hypothesis_id",), nested=True),
    TableSpec("exploration_result_snapshots", ("snapshot_id",), nested=True),
    TableSpec("external_outcome_events", ("id",), nested=True),
)

# Identity review records erased with the subject's source identities (run by
# the connector plane while those ids are still known).
STABLECOIN_LINK_SPEC = TableSpec("stablecoin_identity_links", ("link_id",), ("entity_id",))
PENDING_REVIEW_SPEC = TableSpec(
    "identity_pending_reviews", ("id",),
    ("identify_source_identity_id", "candidate_source_identity_ids"), nested=True)
EVIDENCE_ANCHOR_SPEC = TableSpec("provider_identity_evidence_anchors", ("id",), ("source_identity_id",))


# Per-subject app state: stored Noesis conversations (nothing writes that table
# today; live ones expire from the cache in an hour) the subject had or that
# name them (by principal, by an exact reference anywhere, or by a whole-token
# mention in a message), reward rows naming them anywhere, and their own
# display preferences.
SUBJECT_APP_STATE_SPECS: tuple[TableSpec, ...] = (
    TableSpec("noesis_conversations", ("conversation_id", "id"), ("principal_id",), nested=True, mentions=True),
    TableSpec("rewards", ("reward_id", "id"), ("entity_id", "user_id", "recipient_id", "subject_id"), nested=True),
    TableSpec("viewer_temporal_preferences", ("id",), ("principal_id",)),
)


@dataclass(frozen=True)
class PseudonymSpec:
    """A legal-retention audit table whose person fields are pseudonymized."""

    table: str
    #: Fields that may hold a subject reference (a scalar, or a list of them).
    person_fields: tuple[str, ...]


# Audit evidence kept for its legal retention: the recommendation-execution log
# (the entity acted on, the executor) and identity decision evidence (the
# entity, the subject entity, the operator). The rows, their actions, times and
# hashes stay; only the subject's references are replaced.
AUDIT_PSEUDONYM_SPECS: tuple[PseudonymSpec, ...] = (
    PseudonymSpec("consent_audit_log", ("entity_id", "executed_by", "reviewed_by")),
    PseudonymSpec("identity_decision_evidence", ("entity_id", "subject_entity_id", "operator_id")),
)

PSEUDONYM_PREFIX = "erased:"


def subject_pseudonym(tenant_id: str, ref: str) -> str:
    """A stable keyed pseudonym for ``ref`` in ``tenant_id``.

    HMAC-SHA256 under the identity hashing key, scoped per tenant, so the same
    subject keeps one pseudonym across the audit trail (rows still group) but
    the original reference cannot be recovered or guessed from it.
    """
    from identity.identity.hashing import hash_value

    return PSEUDONYM_PREFIX + hash_value(str(ref), scope=f"dsr_pseudonym:{tenant_id}")[:32]


def _pseudonymized(value: Any, tenant_id: str, refs: frozenset[str]) -> tuple[Any, bool]:
    if isinstance(value, list):
        out, changed = [], False
        for item in value:
            new, did = _pseudonymized(item, tenant_id, refs)
            out.append(new)
            changed = changed or did
        return out, changed
    if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value) in refs:
        return subject_pseudonym(tenant_id, str(value)), True
    return value, False


async def pseudonymize_component(specs: Iterable[PseudonymSpec], tenant_id: str, refs: Iterable[str],
                                 counts: Optional[dict[str, int]] = None) -> dict[str, int]:
    """Replace the subject's references in each audit table's person fields.

    Tenant-scoped; rows are read to exhaustion before any is rewritten. A
    rewritten row records ``subject_pseudonymized_at`` and the reason, and is
    otherwise unchanged. Running it twice changes nothing more.
    """
    from shared.common.common import utc_now

    counts = {} if counts is None else counts
    wanted = frozenset(str(r) for r in refs if r)
    if not wanted:
        return counts
    for spec in specs:
        repo = _repo(spec.table)
        changed = 0
        for row in await _tenant_rows(spec.table, tenant_id):
            update: dict[str, Any] = {}
            for name in spec.person_fields:
                if name not in row:
                    continue
                new, did = _pseudonymized(row[name], tenant_id, wanted)
                if did:
                    update[name] = new
            if not update or not row.get("id"):
                continue
            await repo.update(str(row["id"]), {
                **update, "tenant_id": tenant_id,
                "subject_pseudonymized_at": utc_now().isoformat(),
                "subject_pseudonymized_reason": "dsr_erasure",
            })
            changed += 1
        counts[spec.table] = counts.get(spec.table, 0) + changed
    return counts


async def erase_component(specs: Iterable[TableSpec], tenant_id: str, refs: Iterable[str],
                          counts: Optional[dict[str, int]] = None) -> dict[str, int]:
    counts = {} if counts is None else counts
    refs = frozenset(str(r) for r in refs if r)
    for spec in specs:
        await erase_spec(spec, tenant_id, refs, counts)
    return counts


__all__ = [
    "AUDIT_PSEUDONYM_SPECS",
    "AGENTIC_OBSERVABILITY_SPECS",
    "AGENT_SESSION_SPECS",
    "AGENT_COMMUNICATION_SPECS",
    "AGENT_CORRELATION_SPECS",
    "EVIDENCE_ANCHOR_SPEC",
    "FINANCIAL_HOLDINGS_SPECS",
    "INTELLIGENCE_FINDINGS_SPECS",
    "PENDING_REVIEW_SPEC",
    "PSEUDONYM_PREFIX",
    "PseudonymSpec",
    "STABLECOIN_LINK_SPEC",
    "SUBJECT_APP_STATE_SPECS",
    "TableSpec",
    "erase_component",
    "erase_spec",
    "held_by",
    "pseudonymize_component",
    "subject_pseudonym",
    "tables_of",
]

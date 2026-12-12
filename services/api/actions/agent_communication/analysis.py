"""Structural analysis over stored agent communication (WO-15 3.5).

Everything here reads stored observation rows (and, for the covert-text
heuristics only, decoded natural-language bodies the caller already holds under
``agent_payload``). Nothing is written back to the source layer: every derived
statement is a labelled :class:`Interpretation` that cites the observations it
rests on, or a plainly observed count.

* **Structural clusters** (``structural_cluster``): byte-identical payloads
  (same fingerprint ``recurrence_hash``) sent by two or more senders, or in two
  or more runs. Works on opaque payloads too: no decoding is needed to see that
  the same blob keeps moving.
* **Dark channels** (observed, not interpreted): sender → recipient pairs with
  at least ``DARK_MIN_MESSAGES`` messages, none of which could be decoded.
* **Declared swarms** (``SwarmClaim`` basis ``declared_tree``): agents that
  share a run tree (``run_id`` / ``parent_run_id``), as the runtime declared it.
* **Inferred swarms** (``SwarmClaim`` basis ``inferred``): agents linked across
  run trees by a shared payload cluster, lockstep timing or a shared resource,
  always a ``swarm_inference`` interpretation that names its signals.
* **Covert-text heuristics** (``covert_text_heuristic``): invisible characters,
  Unicode tag characters, mixed-script words and high-entropy tokens inside
  natural language. A heuristic, never a verdict.
* **Language-mix alerts** (observed): a run whose messages were detected in more
  than one language.
* **Contact assessments**: activity, authority and coverage kept apart for each
  sender → recipient pair. The roster in force is the run's declared tree: a
  message inside a run to an agent outside that tree is off-roster, cited with
  both the roster and the initiating message. Without a run there is no roster,
  and authority is ``unknown``.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from shared.agent_communication.contracts import ContactAssessment, Interpretation, SwarmClaim

from .resolution import TOOL_PREFIX

ANALYSIS_VERSION = "structure-1"
CLUSTER_MIN_MESSAGES = 3
DARK_MIN_MESSAGES = 3
LOCKSTEP_SECONDS = 1.0
LOCKSTEP_MIN_HITS = 3
LOCKSTEP_MAX_NEIGHBOURS = 64
LOCKSTEP_MAX_REFS_PER_PAIR = 25
# A payload cluster pairs at most this many of its senders with each other;
# every further sender is linked to one of them, so the pair count stays linear.
CLUSTER_MAX_PAIRED_SENDERS = 32
LANGUAGE_MIN_CONFIDENCE = 0.5
MAX_EVIDENCE_REFS = 25
MAX_RESULTS = 200
INFERRED_SWARM_CAP = 0.6
COVERT_CAP = 0.6

_ZERO_WIDTH = frozenset("​‌‍‎‏⁠⁡⁢⁣⁤﻿᠎")
_TOKEN = re.compile(r"[A-Za-z0-9+/=_\-]{24,}")
_WORD = re.compile(r"\w{3,}", re.UNICODE)
_OPAQUE_STATES = frozenset({"opaque", "not_captured"})


@dataclass
class AnalysisResult:
    interpretations: list[dict[str, Any]] = field(default_factory=list)
    dark_channels: list[dict[str, Any]] = field(default_factory=list)
    swarms: list[dict[str, Any]] = field(default_factory=list)
    language_mix: list[dict[str, Any]] = field(default_factory=list)
    contacts: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def lineage(self) -> list[str]:
        """Every observation any part of this result rests on (for erasure)."""
        refs: set[str] = set()
        for item in self.interpretations:
            refs.update(item.get("lineage_refs") or item["evidence_refs"])
        for group in (self.dark_channels, self.language_mix):
            for item in group:
                refs.update(item.get("lineage_refs") or item["observation_ids"])
        for swarm in self.swarms:
            refs.update(swarm.get("lineage_refs") or ())
        refs.update(c["initiating_observation_id"] for c in self.contacts)
        return sorted(refs)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def interpretations_by_observation(self) -> dict[str, list[dict[str, Any]]]:
        """Each interpretation filed under every observation it cites."""
        out: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in self.interpretations:
            for ref in item["evidence_refs"]:
                out[ref].append(item)
        return dict(out)


def _ts(row: Mapping[str, Any]) -> Optional[datetime]:
    raw = row.get("occurred_at")
    if isinstance(raw, datetime):
        return raw
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _is_agent(ref: str) -> bool:
    return bool(ref) and not ref.startswith(TOOL_PREFIX)


def _agent_recipients(row: Mapping[str, Any]) -> list[str]:
    if row.get("channel") not in ("direct_message", "queue", "inbound_surface", "discovery"):
        return []
    return [r for r in row.get("recipients") or [] if _is_agent(r) and r != row.get("sender")]


def canonical_agent(row: Mapping[str, Any], ref: str) -> Optional[str]:
    """The crosswalk's canonical Agent id for ``ref`` in this row, when resolved."""
    res = row.get("resolution") or {}
    for entry in [res.get("sender") or {}, *(res.get("recipients") or [])]:
        if entry.get("ref") == ref and entry.get("status") == "resolved":
            return entry.get("canonical_agent_entity_id")
    return None


def _interpretation_id(method: str, key: str) -> str:
    return "aci_" + hashlib.sha256(f"{method}|{key}".encode("utf-8")).hexdigest()[:32]


def _interpretation(method: str, key: str, statement: str, confidence: float, refs: list[str],
                    count: int, *, kind: str, detail: Optional[dict[str, Any]] = None,
                    lineage: Optional[Iterable[str]] = None) -> dict[str, Any]:
    """One labelled interpretation.

    ``evidence_refs`` is the display sample (at most ``MAX_EVIDENCE_REFS``);
    ``lineage_refs`` is every observation the statement rests on, so erasing any
    one of them removes the interpretation even when it is not in the sample.
    """
    interp = Interpretation(
        source_observation_id=refs[0], method=method, method_version=ANALYSIS_VERSION, statement=statement,
        confidence=round(confidence, 3), evidence_refs=tuple(refs[:MAX_EVIDENCE_REFS]), evidence_count=count,
    )
    full = sorted({r for r in (lineage if lineage is not None else refs) if isinstance(r, str) and r}
                  | set(interp.evidence_refs))
    return {"interpretation_id": _interpretation_id(method, key), "kind": kind, **asdict(interp),
            "evidence_refs": list(interp.evidence_refs), "lineage_refs": full, "detail": detail or {}}


# ── Structural clusters ─────────────────────────────────────────────────────

def structural_clusters(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        fp = row.get("fingerprint") or {}
        if fp.get("recurrence_hash") and fp.get("shape") != "empty":
            groups[fp["recurrence_hash"]].append(row)
    out: list[dict[str, Any]] = []
    for digest, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        senders = sorted({m.get("sender") for m in members if m.get("sender")})
        runs = sorted({m.get("run_id") for m in members if m.get("run_id")})
        if len(members) < CLUSTER_MIN_MESSAGES or (len(senders) < 2 and len(runs) < 2):
            continue
        fp = members[0].get("fingerprint") or {}
        opaque = sum(1 for m in members if m.get("decode_state") in _OPAQUE_STATES)
        refs = [m["observation_id"] for m in members]
        statement = (f"{len(members)} messages from {len(senders)} sender(s) across {len(runs) or 1} run(s) "
                     f"carry a byte-identical {fp.get('shape', 'unknown')} payload"
                     + (f"; {opaque} could not be decoded" if opaque else "") + ".")
        out.append(_interpretation(
            "structural_cluster", digest, statement, min(0.8, 0.35 + 0.05 * len(members) + 0.05 * len(senders)),
            refs, len(members), kind="payload_cluster",
            detail={"recurrence_hash": digest, "shape": fp.get("shape"), "senders": senders, "runs": runs,
                    "opaque_messages": opaque, "length_bytes": fp.get("length_bytes")}))
        if len(out) >= MAX_RESULTS:
            break
    return out


# ── Dark channels ───────────────────────────────────────────────────────────

def dark_channels(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    pairs: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        for rec in _agent_recipients(row):
            pairs[(row["sender"], rec)].append(row)
    out: list[dict[str, Any]] = []
    for (sender, recipient), msgs in sorted(pairs.items()):
        if len(msgs) < DARK_MIN_MESSAGES or any(m.get("decode_state") not in _OPAQUE_STATES for m in msgs):
            continue
        reasons = Counter(m.get("opaque_reason") or "unknown" for m in msgs)
        stamps = sorted(t for t in (_ts(m) for m in msgs) if t)
        out.append({
            "sender": sender, "recipient": recipient, "messages": len(msgs), "basis": "observed",
            "sender_agent_entity_id": canonical_agent(msgs[0], sender),
            "recipient_agent_entity_id": canonical_agent(msgs[0], recipient),
            "opaque_reasons": dict(sorted(reasons.items())),
            "first_observed_at": stamps[0].isoformat() if stamps else None,
            "last_observed_at": stamps[-1].isoformat() if stamps else None,
            "observation_ids": [m["observation_id"] for m in msgs][:MAX_EVIDENCE_REFS],
            "lineage_refs": sorted(m["observation_id"] for m in msgs),
        })
    return out[:MAX_RESULTS]


# ── Swarms ──────────────────────────────────────────────────────────────────

class _Union:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def run_trees(rows: list[Mapping[str, Any]]) -> dict[str, str]:
    """``{run_id: root run_id}`` over the declared ``parent_run_id`` links.

    A tree's root is the run in it that never declared a parent (the smallest
    such id if the reports name several); a tree in which every run declared a
    parent (a cycle) keeps a stable representative instead.
    """
    uf = _Union()
    has_parent: set[str] = set()
    for row in rows:
        run = row.get("run_id")
        if run:
            uf.find(run)
            if row.get("parent_run_id"):
                uf.union(run, row["parent_run_id"])
                has_parent.add(run)
    component = {run: uf.find(run) for run in list(uf.parent)}
    roots: dict[str, str] = {}
    for run, comp in sorted(component.items()):
        if run not in has_parent:
            roots.setdefault(comp, run)
    return {run: roots.get(comp, comp) for run, comp in component.items()}


def tree_members(rows: list[Mapping[str, Any]], trees: Mapping[str, str]) -> dict[str, set[str]]:
    """Agents the runtime declared into each run tree: senders inside the tree,
    plus agents a delegation inside the tree was addressed to."""
    members: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        root = trees.get(row.get("run_id") or "")
        if not root:
            continue
        if _is_agent(row.get("sender") or ""):
            members[root].add(row["sender"])
        if row.get("delegation_id"):
            members[root].update(_agent_recipients(row))
    return members


def declared_swarms(rows: list[Mapping[str, Any]], trees: Mapping[str, str]) -> list[dict[str, Any]]:
    # Every observation inside a tree can name a member or a run of it, so the
    # whole tree is the swarm's lineage (an erased observation drops the snapshot).
    tree_rows: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        root = trees.get(row.get("run_id") or "")
        if root:
            tree_rows[root].add(row["observation_id"])
    out: list[dict[str, Any]] = []
    for root, agents in sorted(tree_members(rows, trees).items()):
        if len(agents) < 2:
            continue
        claim = SwarmClaim(basis="declared_tree", members=tuple(sorted(agents)))
        runs = sorted(r for r, t in trees.items() if t == root)
        out.append({"swarm_id": "acs_" + hashlib.sha256(f"tree|{root}".encode()).hexdigest()[:24],
                    "basis": claim.basis, "members": list(claim.members), "signals": [],
                    "root_run_id": root, "runs": runs[:MAX_EVIDENCE_REFS], "interpretation": None,
                    "lineage_refs": sorted(tree_rows.get(root, ()))})
    return out[:MAX_RESULTS]


def _lockstep_pairs(rows: list[Mapping[str, Any]]) -> dict[tuple[str, str], list[str]]:
    timed = sorted(((t, r) for r in rows if (t := _ts(r)) and _is_agent(r.get("sender") or "")),
                   key=lambda x: x[0])
    # Bounded work: each message is compared with at most LOCKSTEP_MAX_NEIGHBOURS
    # predecessors inside the window, and each pair keeps at most
    # LOCKSTEP_MAX_REFS_PER_PAIR hits. A pair at the cap still has far more than
    # LOCKSTEP_MIN_HITS, so dropping any one uncited hit cannot undo the signal.
    # A hit cites both participants (the earlier and the later message), so the
    # lineage names an observation of each agent the inference names.
    hits: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    j = 0
    for i, (t, row) in enumerate(timed):
        while (t - timed[j][0]).total_seconds() > LOCKSTEP_SECONDS:
            j += 1
        for k in range(max(j, i - LOCKSTEP_MAX_NEIGHBOURS), i):
            other = timed[k][1]
            if other["sender"] != row["sender"]:
                a, b = sorted((other["sender"], row["sender"]))
                pair = hits[(a, b)]
                if len(pair) < LOCKSTEP_MAX_REFS_PER_PAIR and (not pair or pair[-1][1] != row["observation_id"]):
                    pair.append((other["observation_id"], row["observation_id"]))
    return {p: list(dict.fromkeys(ref for hit in pair for ref in hit))
            for p, pair in hits.items() if len(pair) >= LOCKSTEP_MIN_HITS}


def inferred_swarms(rows: list[Mapping[str, Any]], trees: Mapping[str, str],
                    clusters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agents tied across declared run trees by observed signals."""
    agent_tree: dict[str, set[str]] = defaultdict(set)
    for root, agents in tree_members(rows, trees).items():
        for a in agents:
            agent_tree[a].add(root)
    links: dict[tuple[str, str], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    lineage: dict[tuple[str, str], set[str]] = defaultdict(set)
    # Clusters are linked by index: their refs and lineage are held once, never
    # copied per pair.
    pair_clusters: dict[tuple[str, str], set[int]] = defaultdict(set)

    def _separate(a: str, b: str) -> bool:
        return not (agent_tree.get(a) and agent_tree.get(a) & agent_tree.get(b, set()))

    def _bounded_pairs(names: list[str]) -> Iterable[tuple[str, str]]:
        """All pairs among the first CLUSTER_MAX_PAIRED_SENDERS; each further
        name joins through the first of those it can be inferred with, so
        membership stays complete while the pair count stays linear."""
        head, rest = names[:CLUSTER_MAX_PAIRED_SENDERS], names[CLUSTER_MAX_PAIRED_SENDERS:]
        for i, a in enumerate(head):
            for b in head[i + 1:]:
                yield a, b
        for b in rest:
            anchor = next((a for a in head if _separate(a, b)), None)
            if anchor is not None:
                yield tuple(sorted((anchor, b)))  # type: ignore[misc]

    for ci, c in enumerate(clusters):
        for pair in _bounded_pairs(sorted({s for s in c["detail"]["senders"] if _is_agent(s)})):
            pair_clusters[pair].add(ci)
    for pair in pair_clusters:
        links[pair]  # noqa: B018 - registers the pair; its cluster refs join per component
    for pair, refs in _lockstep_pairs(rows).items():
        links[pair]["timing"].extend(refs[:5])
        lineage[pair].update(refs)
    by_resource: dict[str, dict[str, str]] = defaultdict(dict)
    for row in rows:
        if row.get("channel") == "shared_resource" and row.get("resource_ref") and _is_agent(row.get("sender") or ""):
            by_resource[row["resource_ref"]].setdefault(row["sender"], row["observation_id"])
    for agents in by_resource.values():
        for a, b in _bounded_pairs(sorted(agents)):
            links[(a, b)]["shared_infrastructure"].extend([agents[a], agents[b]])
            lineage[(a, b)].update((agents[a], agents[b]))

    uf = _Union()
    kept: dict[tuple[str, str], dict[str, list[str]]] = {}
    for (a, b), signals in links.items():
        if agent_tree.get(a) and agent_tree.get(a) & agent_tree.get(b, set()):
            continue  # already one declared swarm: nothing to infer
        kept[(a, b)] = signals
        uf.union(a, b)
    components: dict[str, set[str]] = defaultdict(set)
    for a, b in kept:
        components[uf.find(a)].update((a, b))
    out: list[dict[str, Any]] = []
    for root, members in sorted(components.items()):
        if len(members) < 2:
            continue
        signals: dict[str, list[str]] = defaultdict(list)
        full: set[str] = set()
        cluster_ids: set[int] = set()
        for (a, b), sig in kept.items():
            if a in members:
                full |= lineage.get((a, b), set())
                cluster_ids |= pair_clusters.get((a, b), set())
                for name, refs in sig.items():
                    signals[name].extend(refs)
        for ci in sorted(cluster_ids):
            signals["payload_cluster"].extend(clusters[ci]["evidence_refs"][:5])
            full.update(clusters[ci]["lineage_refs"])
        refs = list(dict.fromkeys(r for name in sorted(signals) for r in signals[name]))
        names = tuple(sorted(signals))
        key = "|".join(sorted(members))
        statement = (f"{len(members)} agents outside one declared run tree are linked by "
                     f"{', '.join(n.replace('_', ' ') for n in names)}; this is an inference, not a declared swarm.")
        interp_row = _interpretation("swarm_inference", key, statement,
                                     min(INFERRED_SWARM_CAP, 0.2 + 0.1 * len(names) + 0.02 * len(refs)),
                                     refs, len(refs), kind="inferred_swarm",
                                     detail={"members": sorted(members), "signals": list(names)}, lineage=full)
        claim = SwarmClaim(basis="inferred", members=tuple(sorted(members)), signals=names,
                           interpretation=Interpretation(
                               source_observation_id=interp_row["source_observation_id"], method="swarm_inference",
                               method_version=ANALYSIS_VERSION, statement=statement,
                               confidence=interp_row["confidence"], evidence_refs=tuple(interp_row["evidence_refs"]),
                               evidence_count=interp_row["evidence_count"]))
        out.append({"swarm_id": "acs_" + hashlib.sha256(f"inferred|{key}".encode()).hexdigest()[:24],
                    "basis": claim.basis, "members": list(claim.members), "signals": list(claim.signals),
                    "root_run_id": None, "runs": [], "interpretation": interp_row,
                    "lineage_refs": interp_row["lineage_refs"]})
    return out[:MAX_RESULTS]


# ── Covert text ─────────────────────────────────────────────────────────────

def _entropy(token: str) -> float:
    counts = Counter(token)
    n = len(token)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _scripts(word: str) -> set[str]:
    out: set[str] = set()
    for ch in word:
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            out.add(name.split(" ", 1)[0] if name else "UNKNOWN")
    return out


def covert_text_signals(text: str) -> dict[str, Any]:
    zero_width = sum(1 for ch in text if ch in _ZERO_WIDTH)
    tags = sum(1 for ch in text if 0xE0000 <= ord(ch) <= 0xE007F)
    # Counts only: the words themselves are captured content and must not leave
    # the body's access, retention and erasure through a derived row.
    mixed = sum(1 for w in _WORD.findall(text) if len(_scripts(w) & {"LATIN", "CYRILLIC", "GREEK"}) > 1)
    dense = [t for t in _TOKEN.findall(text) if _entropy(t) >= 4.0]
    signals: dict[str, Any] = {}
    if zero_width:
        signals["invisible_characters"] = zero_width
    if tags:
        signals["unicode_tag_characters"] = tags
    if mixed:
        signals["mixed_script_words"] = mixed
    if dense:
        signals["high_entropy_tokens"] = len(dense)
    return signals


def covert_text(rows: list[Mapping[str, Any]], bodies: Mapping[str, str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        if row.get("payload_kind") != "natural_language":
            continue
        text = bodies.get(row["observation_id"])
        # Signals computed at ingest (while the body was in hand) are on the row;
        # a body the caller supplies is examined afresh.
        signals = covert_text_signals(text) if text else dict(row.get("covert_signals") or {})
        if not signals:
            continue
        weight = (0.25 * bool(signals.get("unicode_tag_characters")) + 0.2 * bool(signals.get("invisible_characters"))
                  + 0.15 * bool(signals.get("mixed_script_words")) + 0.1 * bool(signals.get("high_entropy_tokens")))
        statement = ("Natural-language text carries "
                     + ", ".join(k.replace("_", " ") for k in sorted(signals))
                     + "; these can hide content from a reader, or be harmless formatting.")
        out.append(_interpretation("covert_text_heuristic", row["observation_id"], statement,
                                   min(COVERT_CAP, 0.2 + weight), [row["observation_id"]], 1,
                                   kind="covert_text", detail=signals))
    return out[:MAX_RESULTS]


# ── Language mix ────────────────────────────────────────────────────────────

def language_mix(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    per_run: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        lang, conf = row.get("language"), row.get("language_confidence")
        if row.get("run_id") and lang and conf is not None and float(conf) >= LANGUAGE_MIN_CONFIDENCE:
            per_run[row["run_id"]][lang].append(row["observation_id"])
    out = []
    for run, langs in sorted(per_run.items()):
        if len(langs) > 1:
            out.append({"run_id": run, "basis": "observed",
                        "languages": {k: len(v) for k, v in sorted(langs.items())},
                        "observation_ids": [r for v in langs.values() for r in v][:MAX_EVIDENCE_REFS],
                        "lineage_refs": sorted(r for v in langs.values() for r in v)})
    return out[:MAX_RESULTS]


# ── Contacts ────────────────────────────────────────────────────────────────

def _resolved(row: Mapping[str, Any], ref: str, *, sender: bool) -> bool:
    res = row.get("resolution") or {}
    if sender:
        return (res.get("sender") or {}).get("status") == "resolved"
    return any(r.get("ref") == ref and r.get("status") == "resolved" for r in res.get("recipients") or [])


def contact_assessments(rows: list[Mapping[str, Any]], trees: Mapping[str, str]) -> list[dict[str, Any]]:
    members = tree_members(rows, trees)
    first: dict[tuple[str, str, Optional[str]], Mapping[str, Any]] = {}
    counts: Counter = Counter()
    for row in sorted(rows, key=lambda r: (str(r.get("occurred_at")), r["observation_id"])):
        root = trees.get(row.get("run_id") or "")
        for rec in _agent_recipients(row):
            key = (row["sender"], rec, root)
            counts[key] += 1
            first.setdefault(key, row)
    out: list[dict[str, Any]] = []
    for (sender, rec, root), row in sorted(first.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or "")):
        if not _resolved(row, sender, sender=True):
            coverage = "sender_outside_coverage"
        elif not _resolved(row, rec, sender=False):
            coverage = "recipient_outside_coverage"
        else:
            coverage = "covered"
        off_roster = False
        roster_ref = None
        if root is None:
            authority = "unknown"
        elif rec in members.get(root, set()):
            authority = "confirmed"
        else:
            authority, off_roster, roster_ref = "denied", True, f"declared_tree:{root}"
        assessment = ContactAssessment(
            activity="contact_observed", authority=authority, coverage=coverage, off_roster=off_roster,
            roster_evidence_ref=roster_ref, initiation_evidence_ref=row["observation_id"] if off_roster else None)
        out.append({"sender": sender, "recipient": rec, "root_run_id": root, "messages": counts[(sender, rec, root)],
                    "sender_agent_entity_id": canonical_agent(row, sender),
                    "recipient_agent_entity_id": canonical_agent(row, rec),
                    "initiating_observation_id": row["observation_id"], **asdict(assessment)})
    return out[:MAX_RESULTS * 5]


# ── Entry point ─────────────────────────────────────────────────────────────

def calibrate(items: list[dict[str, Any]], factors: Mapping[str, float]) -> list[dict[str, Any]]:
    """Scale each interpretation's confidence by its method's review calibration."""
    for item in items:
        factor = factors.get(item["method"])
        if factor is not None and factor < 1.0:
            item["detail"] = {**item.get("detail", {}), "uncalibrated_confidence": item["confidence"],
                              "review_calibration": round(factor, 3)}
            item["confidence"] = round(item["confidence"] * factor, 3)
    return items


def review_calibration(reviewed: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """Per method: (correct + ½·partly + 1) / (reviews + 1), at most 1.

    No reviews leaves a method at 1; verdicts of ``wrong`` pull the next run's
    confidence for that method down."""
    tallies: dict[str, Counter] = defaultdict(Counter)
    for row in reviewed:
        for review in row.get("reviews") or []:
            tallies[row.get("method", "")][review.get("verdict")] += 1
    out: dict[str, float] = {}
    for method, c in tallies.items():
        n = sum(c.values())
        out[method] = min(1.0, (c["correct"] + 0.5 * c["partly"] + 1) / (n + 1))
    return out


def analyse(rows: Iterable[Mapping[str, Any]], *, bodies: Optional[Mapping[str, str]] = None,
            calibration: Optional[Mapping[str, float]] = None) -> AnalysisResult:
    """Run every structural analysis over one tenant's stored observations."""
    rows = [r for r in rows if r.get("observation_id") and r.get("sender")]
    tenants = {r.get("tenant_id") for r in rows}
    if len(tenants) > 1:
        raise ValueError("structural analysis runs over one tenant at a time")
    trees = run_trees(rows)
    clusters = structural_clusters(rows)
    covert = covert_text(rows, bodies or {})
    swarms = declared_swarms(rows, trees) + inferred_swarms(rows, trees, clusters)
    result = AnalysisResult(
        interpretations=calibrate(clusters + covert + [s["interpretation"] for s in swarms if s["interpretation"]],
                                  calibration or {}),
        dark_channels=dark_channels(rows), swarms=swarms, language_mix=language_mix(rows),
        contacts=contact_assessments(rows, trees),
    )
    result.stats = {
        "analysis_version": ANALYSIS_VERSION, "observations": len(rows), "run_trees": len(set(trees.values())),
        "payload_clusters": len(clusters), "covert_text": len(covert), "dark_channels": len(result.dark_channels),
        "declared_swarms": sum(1 for s in swarms if s["basis"] == "declared_tree"),
        "inferred_swarms": sum(1 for s in swarms if s["basis"] == "inferred"),
        "language_mix_runs": len(result.language_mix),
        "off_roster_contacts": sum(1 for c in result.contacts if c["off_roster"]),
        "bodies_examined": len(bodies or {}),
    }
    return result


__all__ = [
    "ANALYSIS_VERSION", "AnalysisResult", "analyse", "calibrate", "contact_assessments", "covert_text", "covert_text_signals",
    "dark_channels", "declared_swarms", "inferred_swarms", "language_mix", "review_calibration", "run_trees", "structural_clusters",
]

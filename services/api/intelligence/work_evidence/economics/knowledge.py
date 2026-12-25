"""Evidence time machine: what was known then, what is known now, and what made the difference.

``at`` is when something happened. ``recorded_at`` is when Aether learned it.
``compare`` reads the same periods at two moments of knowledge and tests each
record that arrived in between by running the engine again without it.
``verify_snapshot`` rebuilds a kept result from the exact revisions behind it.

Withdrawn evidence leaves both readings and is only counted.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping, Optional

from ..contracts import instant_key, iso, parse_time
from .contracts import parse_record
from .engine import build_cut, project, scopes, view
from .store import as_records, standing

MAX_TESTED = 100
MAX_READS = 200_000  # records read across all tests, so a large tenant gets fewer tests and not a slow page
# Only these kinds can change what a scope earned, spent or left open.
# A route can take a payment back, and an account can stop a payer from counting as independent.
_COUNTED = frozenset({"mandate", "line", "coverage", "group", "route_leg", "account_link"})
_COMPARED = {"state": "coverage", "independent": "independent", "spend": "spend", "margin": "independent_margin",
             "gaps": "gaps"}
CANNOT: dict[str, str] = {
    "withdrawn": "A record behind this result was withdrawn.",
    "erased": "A person's details were erased from a record behind this result.",
    "expired": "A record behind this result passed its retention limit.",
    "missing": "A record behind this result is no longer held.",
}


class _Reader:
    """One scope read from any set of revisions. Each revision is parsed once."""

    def __init__(self, tenant: str, scope: str, options: Mapping[str, Any]) -> None:
        self.tenant, self.scope, self.options = tenant, scope, options
        self.parsed: dict[tuple[str, int], Any] = {}

    def record(self, row: Mapping[str, Any]) -> Any:
        key = (row["key"], int(row["revision"]))
        if key not in self.parsed:
            self.parsed[key] = parse_record(row["body"])
        return self.parsed[key]

    def read(self, rows: Mapping[str, Mapping[str, Any]]) -> Optional[dict[str, Any]]:
        """The scope's view, or None when these revisions do not contain the scope."""
        cut = build_cut([self.record(r) for r in rows.values()], tenant=self.tenant, **self.options)
        keys = scopes(cut).get(self.scope)
        return None if keys is None else view(cut, self.scope, keys)


def compare(rows: Iterable[Mapping[str, Any]], *, tenant: str, scope: str, then: Any, now: Any = None,
            **cut_options: Any) -> dict[str, Any]:
    """Read ``scope`` as known at ``then`` and at ``now`` (everything held, when omitted).

    ``because`` lists the records whose change alone moves the answer, tested both
    ways: taken out of the later reading, and added to the earlier one. Those that
    bring the whole earlier answer back come first. At most ``MAX_TESTED`` records
    are tested, fewer when ``MAX_READS`` is reached, nearest to the scope first.
    ``not_tested`` counts the rest.
    """
    held = list(rows)
    before_at, after_at = parse_time(then, "then"), parse_time(now, "now") if now is not None else None
    if after_at is not None and after_at < before_at:
        raise ValueError("then_is_after_now")
    old = {r["key"]: r for r in standing(held, before_at) if r["kind"] in _COUNTED}
    new = {r["key"]: r for r in standing(held, after_at) if r["kind"] in _COUNTED}
    reader = _Reader(tenant, scope, cut_options)
    was, is_now = reader.read(old), reader.read(new)
    if was is None and is_now is None:
        raise KeyError("scope_not_found")
    periods = _differences(was, is_now)
    changed = _answer(was) != _answer(is_now)
    because: list[dict[str, Any]] = []
    untested = 0
    if changed:
        arrived = [key for key in new if key not in old or old[key]["revision"] != new[key]["revision"]]
        members = {m for v in (was, is_now) if v for m in v["mandates"]}
        lines = [r["body"] for r in new.values() if r["kind"] == "line" and _near(r["body"], members)]
        touched = members | {x[f] for x in lines for f in ("operation", "payer") if x.get(f)}
        arrived.sort(key=lambda key: (not _near(new[key]["body"], touched), key))
        tested = arrived[:min(MAX_TESTED, max(1, MAX_READS // (len(old) + len(new))))]
        untested = len(arrived) - len(tested)
        for key in tested:
            found = _test(reader, key, old, new, was, is_now)
            if found:
                because.append(found)
        because.sort(key=lambda b: (not b["restores"], instant_key(b["recorded_at"]), b["kind"], b["record_id"]))
    return {
        "scope": scope, "then": iso(before_at), "now": iso(after_at) if after_at else None, "changed": changed,
        "coverage_then": was["independent_coverage"] if was else None,
        "coverage_now": is_now["independent_coverage"] if is_now else None,
        "periods": periods, "because": because, "not_tested": untested,
        "withdrawn": len({r["key"] for r in held if r["state"] != "active"}),
    }


def _near(held: Mapping[str, Any], touched: set[str]) -> bool:
    named = {"route_leg": ("operation",), "account_link": ("account_ref", "mandate")}.get(
        held["kind"], ("mandate", "supplier"))
    return held["kind"] == "mandate" or any(held.get(f) in touched for f in named)


def _short(period: Mapping[str, Any]) -> dict[str, Any]:
    return {name: period[source] for name, source in _COMPARED.items()}


def _answer(read: Optional[Mapping[str, Any]]) -> Optional[list[dict[str, Any]]]:
    return [_short(p) for p in read["periods"]] if read else None


def _differences(was: Optional[Mapping[str, Any]], is_now: Optional[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    shape = (is_now or was or {})["periods"]
    for i, period in enumerate(shape):
        a = _short(was["periods"][i]) if was else None
        b = _short(is_now["periods"][i]) if is_now else None
        out.append({"index": i, "start": period["start"], "end": period["end"], "then": a, "now": b,
                    "changed": [name for name in _COMPARED if (a or {}).get(name) != (b or {}).get(name)]})
    return out


def _test(reader: _Reader, key: str, old: Mapping[str, Any], new: Mapping[str, Any], was: Optional[Mapping[str, Any]],
          is_now: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    row, previous = new[key], old.get(key)
    without = {k: r for k, r in new.items() if k != key}
    if previous:
        without[key] = previous
    undone = _answer(reader.read(without))
    if undone == _answer(is_now) and _answer(reader.read({**old, key: row})) == _answer(was):
        return None
    return {"kind": row["kind"], "record_id": row["natural_id"], "revision": int(row["revision"]),
            "recorded_at": row["recorded_at"], "correction_reason": row.get("correction_reason"),
            "change": "corrected" if previous else "added", "restores": undone == _answer(was)}


def _cannot(out: dict[str, Any], why: Counter[str]) -> dict[str, Any]:
    return {**out, "state": "cannot_rebuild", "rebuilt_digest": None,
            "why": [{"code": code, "count": n, "text": CANNOT.get(code, "This result was emptied.")}
                    for code, n in sorted(why.items())]}


def verify_snapshot(snapshot_row: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Rebuild a kept result from the revisions in its manifest and compare the digests.

    ``why`` counts what is gone and never names it.
    """
    held = {(r["key"], int(r["revision"])): r for r in rows}
    gone = {key for (key, _), r in held.items() if r["state"] != "active"}
    why: Counter[str] = Counter()
    used, erased = [], 0
    for key, revision in snapshot_row["manifest"]:
        row = held.get((key, int(revision)))
        if key in gone:
            why["withdrawn"] += 1
        elif row is None:
            why["missing"] += 1
        else:
            erased += bool(row.get("subject_erased"))
            used.append(row)
    if snapshot_row["state"] != "current" and not why:
        why[snapshot_row["state"]] = 1  # emptied for a reason these rows no longer show
    if why and erased:
        why["erased"] = max(why["erased"], erased)
    out = {"snapshot_id": snapshot_row["snapshot_id"], "kept_digest": snapshot_row["digest"]}
    if why:
        return _cannot(out, why)
    options = dict(snapshot_row["params"])
    scope = options.pop("scope")
    cut = build_cut(as_records(used), tenant=str(snapshot_row.get("tenant_id") or ""), **options)
    rebuilt = project(cut) if scope is None else project(cut, [scope])
    same = rebuilt["digest"] == snapshot_row["digest"] and rebuilt == snapshot_row["result"]
    if erased and not same:
        return _cannot(out, Counter(erased=erased))
    return {**out, "state": "matches" if same else "differs", "rebuilt_digest": rebuilt["digest"], "why": []}


__all__ = ["CANNOT", "MAX_TESTED", "compare", "verify_snapshot"]

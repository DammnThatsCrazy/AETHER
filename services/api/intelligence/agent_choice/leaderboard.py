"""A workspace's own agents, ranked by the share of accepted work that held, and what the work cost people.

The share is adjusted for the kind of task: an agent is compared with what the other agents' share for
the same kinds would give, by moving its odds, and only over kinds that other agents do often enough. Ranges that overlap, also
in a chain, share a rank. Below twenty comparable pieces an agent is not ranked.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from intelligence.agent_choice.held import FOLLOW_UP, Work

NEEDED = 20
_Z = 1.959964               # 95 percent


def _range(held: int, of: int) -> tuple[float, float]:
    """Wilson's range for a share."""
    share, z2 = held / of, _Z * _Z
    middle, reach = share + z2 / (2 * of), _Z * math.sqrt(share * (1 - share) / of + z2 / (4 * of * of))
    return (middle - reach) / (1 + z2 / of), (middle + reach) / (1 + z2 / of)


def _near(held: float, of: int) -> float:
    """A share that is never exactly none or all, so that it has odds."""
    return (held + 0.5) / (of + 1)


def _odds(share: float) -> float:
    return math.log(share / (1 - share))


def _move(share: float, shift: float) -> float:
    """The share with its odds moved. It stays between none and all, however far it is moved."""
    share = min(1.0, max(0.0, share))
    return round(share if share in (0.0, 1.0) else 1 / (1 + math.exp(-_odds(share) - shift)), 4)


def _rank(rows: list[dict[str, Any]]) -> None:
    rows.sort(key=lambda row: (-row["adjusted"], row["agent"]))
    # Best upper end first, so that a chain of overlaps is walked from the top.
    ordered = sorted(rows, key=lambda row: (-row["high"], row["agent"]))
    rank, lowest = 1, None
    for place, row in enumerate(ordered, 1):
        if lowest is not None and row["high"] < lowest:
            rank, lowest = place, None
        row["rank"] = rank
        lowest = row["low"] if lowest is None else min(lowest, row["low"])


def board(works: Iterable[Work]) -> dict[str, Any]:
    by_agent: dict[str, list[Work]] = defaultdict(list)
    for work in works:
        by_agent[work.agent].append(work)
    followed = {agent: [work for work in made if work.state in ("held", "taken_back")] for agent, made in by_agent.items()}
    by_kind: dict[Optional[str], dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    of, held = Counter(), Counter()
    for agent, made in followed.items():
        for work in made:
            by_kind[work.kind][agent][0] += work.state == "held"
            by_kind[work.kind][agent][1] += 1
            of[work.kind] += 1
            held[work.kind] += work.state == "held"
    # Whoever does most of a kind still has enough work of others beside it. The same kinds count for everybody.
    shared = [kind for kind, agents in by_kind.items() if of[kind] - max(all_of for _, all_of in agents.values()) >= NEEDED]
    total = sum(of[kind] for kind in shared)
    rows = []
    for agent, made in by_agent.items():
        states = Counter(work.state for work in made)
        done, compared = followed[agent], [work for work in followed[agent] if work.kind in shared]
        row: dict[str, Any] = {
            "agent": agent, "state": "not_ranked", "reason": None, "rank": None, "share": round(states["held"] / len(done), 4) if done else None,
            "adjusted": None, "low": None, "high": None, "held": states["held"], "followed_up": len(done), "compared": len(compared),
            "accepted": sum(work.accepted_at is not None for work in made), "not_over": states["not_over"], "unclear": states["unclear"],
            "finished": sum(work.end == "finished" for work in made), "failed": sum(work.end == "failed" for work in made),
            "rejected": sum(any(how == "rejected" for how, _ in work.taken_back) for work in made),
            "no_verdict": sum(work.end == "finished" and not (work.reviews or work.taken_back or work.doubts) for work in made),
        }
        if len(done) < NEEDED:
            row["reason"] = "unclear" if len(done) + states["unclear"] >= NEEDED else "too_few"
        elif len(compared) < NEEDED:
            row["reason"] = "nothing_to_compare"
        else:
            kept = sum(work.state == "held" for work in compared)
            # What the others' share for each kind gives over the workspace's mix of kinds, and over this agent's.
            others = {kind: _near(held[kind] - by_kind[kind][agent][0], of[kind] - by_kind[kind][agent][1]) for kind in shared}
            mine = Counter(work.kind for work in compared)
            shift = _odds(sum(others[kind] * of[kind] for kind in shared) / total) - _odds(sum(others[kind] * mine[kind] for kind in shared) / len(compared))
            low, high = _range(kept, len(compared))
            # Moved, a clean sheet of easy work is no longer proof of a clean sheet.
            share = _near(kept, len(compared)) if abs(shift) > 1e-9 else kept / len(compared)
            row.update(state="ranked", adjusted=_move(share, shift), low=_move(low, shift), high=_move(high, shift))
        rows.append(row)
    ranked = [row for row in rows if row["state"] == "ranked"]
    if len(ranked) == 1:
        ranked[0].update(state="not_ranked", reason="nobody_to_rank_with", adjusted=None, low=None, high=None)
        ranked = []
    _rank(ranked)
    ranked.sort(key=lambda row: (row["rank"], -row["adjusted"], row["agent"]))
    rest = sorted((row for row in rows if row["state"] != "ranked"), key=lambda row: (-row["followed_up"], -row["finished"], row["agent"]))
    return {"agents": [*ranked, *rest], "needed": NEEDED, "days": FOLLOW_UP.days, "kinds_recorded": len({kind for kind in of if kind})}


def effort(works: Iterable[Work]) -> dict[str, Any]:
    """What came back to people, for each kind of work. It measures the work, never a person."""
    kinds: dict[Optional[str], Counter] = defaultdict(Counter)
    for work in works:
        back = [how for how, _ in work.taken_back]
        kinds[work.kind].update({
            "works": 1, "reviews": work.reviews, "rejected": back.count("rejected"), "reopened": back.count("reopened"),
            "reversed": len(back) - back.count("rejected") - back.count("reopened"), "corrected": work.corrections, "asked_again": work.asked_again})
    names = ("works", "reviews", "rejected", "reopened", "reversed", "corrected", "asked_again")
    return {"kinds": [{"kind": kind, **{name: count[name] for name in names}}
                      for kind, count in sorted(kinds.items(), key=lambda item: (-item[1]["works"], item[0] or ""))]}


def session_effort(requests: list[int], *, more: bool = False) -> dict[str, Any]:
    """A person's own imported sessions: how often each was asked for something again. Why is not recorded."""
    return {"sessions": len(requests), "more": more, "asked_further": sum(count > 1 for count in requests),
            "further_requests": sum(max(0, count - 1) for count in requests)}

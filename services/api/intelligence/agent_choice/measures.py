"""The rates of the agent-choice program, each beside what it was counted from and what was left out.

A rate whose denominator is not known is withheld, with the reason. Without the agent's own
log nobody can say how many decisions Aether never saw, so every number is about observed
decisions only. Nothing here names a person, and nothing is stored.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.decisions import _OUTCOME as ENDS
from intelligence.agent_behavior.facts import AgentFact, fact_order
from intelligence.agent_behavior.read_models import decision_parts
from intelligence.agent_behavior.selection import read_selection
from intelligence.agent_choice.ghosts import moment
from intelligence.agent_choice.worlds import decisions_in
from shared.temporal.instant import coerce_utc_lenient

FOLLOW_UP = timedelta(days=7)


def rate(numerator: int, denominator: Optional[int], *, excluded: Optional[Counter] = None, withheld: Optional[str] = None,
         nothing: str = "no_decision_qualifies", **more: Any) -> dict[str, Any]:
    """One measure. ``withheld`` says why there is no rate, though the counts stay visible."""
    if withheld is None and not denominator:
        withheld = nothing
    return {"numerator": numerator, "denominator": denominator, "withheld": withheld,
            "rate": None if withheld else round(numerator / denominator, 4),      # type: ignore[operator]
            "excluded": dict(sorted((excluded or Counter()).items())), **more}


def _followed_up(envelope: dict[str, Any], group: list[AgentFact]) -> bool:
    """Whether the decision's end is on record, or its source says that it watched for seven days."""
    if any(f.event_type in ENDS for f in group):
        return True
    until = max((at for f in group if (at := coerce_utc_lenient(f.attr("followUpThrough", "follow_up_through") or ""))), default=None)
    return until is not None and until >= moment(envelope["opened_at"]) + FOLLOW_UP


def _recovered(option: str, said: dict[str, Any], group: list[AgentFact]) -> bool:
    """Whether somebody else confirmed that a replacement worked, after it took over."""
    at = {f.event_id: place for place, f in enumerate(sorted(group, key=fact_order))}
    left = next(at[move["evidence"][0]] for move in said["switches"] if move["from"] == option)
    return any(at[done] > at[move["evidence"][0]] >= left
               for move in said["switches"] if move["to"] != option for done in said["fulfilled"].get(move["to"], ()))


def measures(facts: Iterable[AgentFact], start: Optional[str], end: Optional[str], *, option: Optional[str] = None,
             agent: Optional[str] = None, logged: Optional[int] = None, truncated: bool = False,
             earlier: frozenset = frozenset()) -> dict[str, Any]:
    """Coverage of every decision in the period and, for ``option``, how often it was selected, replaced and fulfilled.

    ``logged``: how many decisions the agent's own log holds for the same period and agents."""
    read = [(envelope, group, read_selection(envelope, group, decision_parts(group)["switches"]))
            for envelope, group, _ in decisions_in(list(facts), start, end, agent, earlier)]
    cut = "source_truncated" if truncated else None
    whole = sum(envelope["candidates"]["completeness"] == "complete" and bool(said["eligible"]) for envelope, _, said in read)
    not_logged = "no_independent_log" if logged is None else "log_is_smaller_than_the_record" if logged < len(read) else None
    answer: dict[str, Any] = {
        "scope": "observed_records_only", "option": option, "decisions": len(read),
        "options": sorted({name for envelope, _, _ in read for name in envelope["opportunity"]["available"]})[:200],
        "bases": dict(sorted(Counter(said["basis"] for _, _, said in read if said["first"]).items())),
        "coverage": rate(whole, logged, withheld=cut or not_logged),
        "selection": None, "substitution": None, "fulfilled": None,
    }
    if option is None:
        return answer
    about = [item for item in read if option in (*item[0]["opportunity"]["available"], item[2]["first"])]
    left_out = Counter(said["excluded"] for _, _, said in about if said["excluded"])
    counted = [said for _, _, said in about if not said["excluded"]]
    left_out["option_not_eligible"] = sum(option not in said["eligible"] for said in counted)
    counted = [said for said in counted if option in said["eligible"]]
    answer["selection"] = rate(sum(said["first"] == option for said in counted), len(counted), excluded=+left_out, withheld=cut)

    began = [item for item in about if item[2]["first"] == option]
    followed = [item for item in began if _followed_up(item[0], item[1])]
    replaced = [(said, next(move for move in said["switches"] if move["from"] == option), group)
                for _, group, said in followed if any(move["from"] == option for move in said["switches"])]
    answer["substitution"] = rate(
        len(replaced), len(followed), excluded=+Counter(follow_up_not_recorded=len(began) - len(followed)), withheld=cut,
        reasons=dict(sorted(Counter(move["reason"] or "unknown" for _, move, _ in replaced).items())),
        replaced_by=dict(sorted(Counter(move["to"] for _, move, _ in replaced).items())),
        recovered=sum(_recovered(option, said, group) for said, _, group in replaced))
    answer["fulfilled"] = sum(option in said["fulfilled"] for _, _, said in about)
    return answer

"""An estimate of choices nobody made, shown only where it has proved better than a plain guess.

It learns how often each agent used one option over another when both were open, and falls
back on the whole workspace. It is scored on the newest decisions, which it did not learn
from, against a baseline that always guesses the option used most. It then gives shares over
many decisions together, never a pick for one: each decision adds how strong the habits are. An option that was never open is not estimated.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from math import comb
from typing import Any, Iterable, Optional

from intelligence.agent_choice.ghosts import moment

MIN_SCORED = 30
MIN_SHARED = 10
LEARNED = 0.7
LEVEL = 0.05
_PRIOR = 2          # how many decisions of its own outweigh the workspace


class _Habits:
    """``wins[agent][x, y]``: how often the agent used x while y was open too. None stands for the workspace."""

    def __init__(self, past: Iterable[dict[str, Any]]) -> None:
        self.wins: dict[Optional[str], Counter] = defaultdict(Counter)
        self.used: Counter = Counter()
        for one in past:
            self.used[one["used"]] += 1
            for other in one["open"]:
                if other != one["used"]:
                    self.wins[one["agent"]][one["used"], other] += 1
                    self.wins[None][one["used"], other] += 1

    def _over(self, agent: Optional[str], x: str, y: str) -> float:
        all_, own = self.wins[None], self.wins[agent]
        prior = (all_[x, y] + 1) / (all_[x, y] + all_[y, x] + 2)
        return (own[x, y] + _PRIOR * prior) / (own[x, y] + own[y, x] + _PRIOR)

    def weights(self, agent: Optional[str], options: list[str]) -> dict[str, float]:
        """How strongly the habits point at each option. They add up to one, and with two options they are the habit itself."""
        raw = {x: 1 / (sum(1 / self._over(agent, x, y) for y in options if y != x) - (len(options) - 2)) for x in options}
        total = sum(raw[x] for x in sorted(raw))
        return {x: weight / total for x, weight in raw.items()}

    def guess(self, agent: Optional[str], options: list[str]) -> str:
        weights = self.weights(agent, options)
        return min(options, key=lambda x: (-round(weights[x], 9), x))

    def baseline(self, options: list[str]) -> str:
        return min(options, key=lambda x: (-self.used[x], x))


def _better(wins: int, losses: int) -> bool:
    """One-sided sign test over the decisions where only one of the two was right."""
    tries = wins + losses
    return bool(tries) and sum(comb(tries, k) for k in range(wins, tries + 1)) / 2 ** tries <= LEVEL


def estimate(past: Iterable[dict[str, Any]], contested: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """``past``: decisions with ``at``, ``used_at``, ``agent``, ``open`` and ``used``. ``contested``: ``agent`` and ``open`` of those to estimate."""
    choices = sorted((one for one in past if len(one["open"]) > 1 and one["used"] in one["open"]), key=lambda one: moment(one["at"]))
    contested = list(contested)
    edge = moment(choices[int(len(choices) * LEARNED)]["at"]) if choices else None
    held = [one for one in choices if moment(one["at"]) >= edge]
    known = {name for one in choices for name in one["open"]}
    open_ = [one for one in contested if known.issuperset(one["open"])]
    answer = {"state": "locked", "reason": None, "scored": len(held), "needed": MIN_SCORED, "score": None, "baseline": None,
              "estimated": len(open_), "not_estimated": len(contested) - len(open_), "shares": []}
    if len(held) < MIN_SCORED:
        return {**answer, "reason": "too_few"}
    learned = _Habits(one for one in choices if moment(one["at"]) < edge and moment(one["used_at"]) < edge)
    results = [(learned.guess(one["agent"], one["open"]) == one["used"], learned.baseline(one["open"]) == one["used"]) for one in held]
    answer |= {"score": round(sum(ours for ours, _ in results) / len(held), 3), "baseline": round(sum(plain for _, plain in results) / len(held), 3)}
    if not _better(results.count((True, False)), results.count((False, True))):
        return {**answer, "reason": "not_better"}
    if len(open_) < MIN_SHARED:
        return {**answer, "reason": "few_contestable"}
    habits = _Habits(choices)
    shares: Counter = Counter()
    for one in sorted(open_, key=lambda one: (one["agent"] or "", one["open"])):
        shares.update(habits.weights(one["agent"], one["open"]))
    return {**answer, "state": "unlocked", "shares": [
        {"option": name, "share": round(count / len(open_), 3)} for name, count in sorted(shares.items(), key=lambda item: (-item[1], item[0]))]}

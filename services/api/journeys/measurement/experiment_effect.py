"""What a test with a control group can and cannot show.

An effect is claimed only when the design allows it: a control group that stayed unexposed, groups
that were alike beforehand, enough people or whole groups to count, and an interval that leaves out
zero. In every other case the numbers are described and called an association. A supported effect
belongs to this test: its people, its measure and its period. It never proves that one post, entry
or person moved another.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from shared.temporal.instant import try_parse_instant

MIN_OUTCOMES = 5        # with and without the outcome, in each group
MIN_GROUPS = 5          # whole groups on each side, when groups were assigned
LEVEL = 0.05            # a test may ask for a stricter one, never a looser one


def _at(value: Any) -> Optional[datetime]:
    return try_parse_instant(str(value))[0] if value else None


def _mean_and_error(units: Mapping[str, list[bool]], grouped: bool) -> tuple[float, float]:
    people = [hit for hits in units.values() for hit in hits]
    rate = sum(people) / len(people)
    if not grouped:
        return rate, rate * (1 - rate) / len(people)
    # People in one group are alike, so the group is what was sampled.
    rates = [sum(hits) / len(hits) for hits in units.values()]
    return statistics.fmean(rates), statistics.variance(rates) / len(rates) if len(rates) > 1 else math.inf


def _level(asked: Any) -> float:
    try:
        return min(float(asked), LEVEL) if asked and float(asked) > 0 else LEVEL
    except (TypeError, ValueError):
        return LEVEL


def _errors_wide(level: float) -> float:
    """How many standard errors lie on each side of an interval at this level."""
    return statistics.NormalDist().inv_cdf(1 - level / 2)


def _difference(treated: Mapping[str, list[bool]], control: Mapping[str, list[bool]], grouped: bool) -> dict[str, Any]:
    (a, va), (b, vb) = _mean_and_error(treated, grouped), _mean_and_error(control, grouped)
    error = math.sqrt(va + vb)
    return {"treatment_rate": a, "control_rate": b, "difference": a - b, "error": error,
            "low": a - b - _errors_wide(LEVEL) * error, "high": a - b + _errors_wide(LEVEL) * error}


def effect_of(experiment: Mapping[str, Any], *, assignments: Iterable[Mapping[str, Any]],
              exposures: Iterable[Mapping[str, Any]], outcomes: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts, the difference with its interval, and whether it may be called an effect. Names nobody."""
    start, end = _at(experiment.get("start_at") or experiment.get("started_at")), _at(experiment.get("end_at") or experiment.get("stopped_at"))
    grouped = experiment.get("assignment_unit") == "group"
    level = _level(experiment.get("statistical_significance_threshold"))
    assignments = list(assignments)
    cells: dict[str, set[str]] = defaultdict(set)
    group: dict[str, str] = {}
    for a in assignments:
        cells[str(a["subject"])].add(str(a["cell"]))
        group[str(a["subject"])] = str(a.get("group") or a["subject"])
    # Without its group a person is not a group of one: how alike the people are is then unknown.
    nameless = grouped and any(not a.get("group") for a in assignments)
    blocked: set[str] = {"groups_not_recorded"} if nameless else set()
    if start is None or end is None or end <= start:
        blocked.add("period_not_set")
    if any(len(found) > 1 for found in cells.values()):
        blocked.add("person_in_both_groups")
    cell = {who: next(iter(found)) for who, found in cells.items() if len(found) == 1 and found <= {"treatment", "control"}}
    sides_of_group: dict[str, set[str]] = defaultdict(set)
    for who, side in cell.items():
        sides_of_group[group[who]].add(side)
    if grouped and any(len(sides) > 1 for sides in sides_of_group.values()):
        blocked.add("group_on_both_sides")
    sizes = {side: sum(c == side for c in cell.values()) for side in ("treatment", "control")}

    def during(row: Mapping[str, Any]) -> bool:
        at = _at(row.get("at"))
        return at is not None and start is not None and end is not None and start <= at < end

    exposures, outcomes = list(exposures), list(outcomes)
    reached = [e for e in exposures if cell.get(str(e["subject"])) == "control" and during(e)]
    spill = sum(cell.get(str(e.get("from"))) == "treatment" for e in reached)
    if reached:
        blocked.add("control_group_was_exposed")
    if any(_at(row.get("at")) is None for row in [*exposures, *outcomes]):
        blocked.add("some_records_have_no_time")

    def units(side: str, hit: set[str]) -> dict[str, list[bool]]:
        found: dict[str, list[bool]] = defaultdict(list)
        for who, c in cell.items():
            if c == side:
                found[group[who]].append(who in hit)
        return found

    result: dict[str, Any] = {
        "people": sizes, "groups": {s: len(units(s, set())) for s in sizes} if grouped and not nameless else None,
        "outcomes": None, "treatment_rate": None, "control_rate": None, "difference": None, "interval_95": None, "significance_threshold": level,
        "smallest_effect_it_could_find": None, "control_exposed": len({str(e["subject"]) for e in reached}),
        "reached_from_treatment": spill,
    }
    if not sizes["treatment"] or not sizes["control"]:
        blocked.add("no_control_group" if not sizes["control"] else "no_treatment_group")
    elif start is not None and end is not None and end > start:
        hit = {str(o["subject"]) for o in outcomes if during(o)}
        counts = {s: sum(who in hit for who, c in cell.items() if c == s) for s in sizes}
        found = _difference(units("treatment", hit), units("control", hit), grouped and not nameless)
        result["outcomes"] = counts
        result |= {k: round(found[k], 6) for k in ("treatment_rate", "control_rate", "difference")}
        if result["groups"] and min(result["groups"].values()) < MIN_GROUPS:
            blocked.add("too_few_groups")
        if any(min(counts[s], sizes[s] - counts[s]) < MIN_OUTCOMES for s in sizes):
            blocked.add("too_few_outcomes")
        if not nameless and math.isfinite(found["error"]):
            smallest = (_errors_wide(level) + 0.84) * found["error"]             # 80% power at this level
            result["interval_95"] = [round(found["low"], 6), round(found["high"], 6)]
            result["smallest_effect_it_could_find"] = round(smallest, 6)
            planned = experiment.get("minimum_detectable_effect")
            if planned and smallest > float(planned):
                blocked.add("too_small_for_its_plan")
            if abs(found["difference"]) <= _errors_wide(level) * found["error"]:
                blocked.add("no_difference_shown")
        earlier = {str(o["subject"]) for o in outcomes if (at := _at(o.get("at"))) and at < start}
        if earlier and not nameless:
            past = _difference(units("treatment", earlier), units("control", earlier), grouped)
            if math.isfinite(past["error"]) and not past["low"] <= 0 <= past["high"]:
                blocked.add("groups_differed_before")
        elif not earlier:
            result["note"] = "nothing_known_from_before"
    return {
        **result, "blocked_by": sorted(blocked), "claim": "association_only" if blocked else "effect_in_this_test",
        "scope": {"measure": experiment.get("primary_metric"), "unit": "group" if grouped else "person",
                  "from": start and start.isoformat(), "to": end and end.isoformat()},
        "proves_single_links": False,
    }


__all__ = ["MIN_GROUPS", "MIN_OUTCOMES", "effect_of"]

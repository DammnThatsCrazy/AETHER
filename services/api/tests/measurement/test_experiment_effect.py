"""A difference is called an effect only when the test could show one."""
from __future__ import annotations

import pytest

from journeys.measurement.experiment_effect import effect_of

TEST = {"start_at": "2026-11-01T00:00:00Z", "end_at": "2026-11-15T00:00:00Z", "primary_metric": "first_entry"}
IN, BEFORE = "2026-11-05T00:00:00Z", "2026-10-20T00:00:00Z"


def people(n=100, **extra):
    return [{"subject": f"{cell}{i}", "cell": cell, **extra} for cell in ("treatment", "control") for i in range(n)]


def hits(treated, control, at=IN):
    return [{"subject": f"{cell}{i}", "at": at} for cell, n in (("treatment", treated), ("control", control)) for i in range(n)]


def run(treated=60, control=30, *, exposures=(), assignments=None, extra=(), **changes):
    return effect_of({**TEST, **changes}, assignments=people() if assignments is None else assignments, exposures=exposures,
                     outcomes=[*hits(treated, control), *extra])


def test_a_clean_test_shows_an_effect_for_itself_only():
    found = run()
    assert (found["claim"], found["blocked_by"], found["difference"]) == ("effect_in_this_test", [], 0.3)
    assert found["interval_95"][0] > 0.1 and found["people"] == {"treatment": 100, "control": 100}
    assert found["proves_single_links"] is False and found["scope"]["measure"] == "first_entry"
    assert "control1" not in str(found)                                   # counts, never people


@pytest.mark.parametrize("reason, kwargs", [
    ("control_group_was_exposed", {"exposures": [{"subject": "control7", "from": "treatment1", "at": IN}]}),
    ("no_control_group", {"assignments": [p for p in people() if p["cell"] == "treatment"]}),
    ("person_in_both_groups", {"assignments": [*people(), {"subject": "control1", "cell": "treatment"}]}),
    ("no_difference_shown", {"treated": 32, "control": 30}),
    ("too_few_outcomes", {"treated": 20, "control": 2}),
    ("groups_differed_before", {"extra": hits(50, 10, BEFORE)}),
    ("too_small_for_its_plan", {"minimum_detectable_effect": 0.05}),
    ("some_records_have_no_time", {"extra": [{"subject": "treatment99", "at": None}]}),
    ("period_not_set", {"end_at": None}),
])
def test_anything_that_could_explain_the_difference_blocks_the_claim(reason, kwargs):
    found = run(**kwargs)
    assert found["claim"] == "association_only" and reason in found["blocked_by"]


def test_what_reached_the_control_group_is_counted():
    found = run(exposures=[{"subject": "control7", "from": "treatment1", "at": IN}, {"subject": "control7", "from": "x", "at": IN},
                           {"subject": "control8", "from": "x", "at": BEFORE}])
    assert (found["control_exposed"], found["reached_from_treatment"]) == (1, 1)


def test_alike_groups_before_the_test_are_no_obstacle():      # control
    assert run(extra=hits(20, 20, BEFORE))["claim"] == "effect_in_this_test"


def test_whole_groups_are_counted_as_groups():
    def member(cell, i, size):
        return {"subject": f"{cell}{i}", "cell": cell, "group": f"{cell}-g{i // size}"}

    two = [member(cell, i, 50) for cell in ("treatment", "control") for i in range(100)]
    assert "too_few_groups" in run(assignments=two, assignment_unit="group")["blocked_by"]
    # The outcomes sit in a few groups, so what looks clear per person is not clear per group.
    ten = [member(cell, i, 10) for cell in ("treatment", "control") for i in range(100)]
    by_group = run(assignments=ten, assignment_unit="group")
    assert by_group["groups"] == {"treatment": 10, "control": 10} and "no_difference_shown" in by_group["blocked_by"]
    assert run(assignments=ten)["claim"] == "effect_in_this_test"


def test_a_stricter_test_needs_a_clearer_difference():
    # 45 against 30 of 100 is outside the 95% interval of chance, not outside the 99.9% one.
    assert run(45, 30)["claim"] == "effect_in_this_test"
    strict = run(45, 30, statistical_significance_threshold=0.001)
    assert (strict["claim"], strict["blocked_by"], strict["significance_threshold"]) == ("association_only", ["no_difference_shown"], 0.001)
    assert strict["interval_95"] == run(45, 30)["interval_95"]
    assert strict["smallest_effect_it_could_find"] > run(45, 30)["smallest_effect_it_could_find"]
    assert run(60, 20, statistical_significance_threshold="0.001")["claim"] == "effect_in_this_test"


def test_a_looser_setting_never_makes_an_effect_out_of_chance():
    loose = run(38, 30, statistical_significance_threshold=0.5)
    assert (loose["claim"], loose["significance_threshold"]) == ("association_only", 0.05)


def test_groups_that_nobody_recorded_are_not_made_up_from_people():
    for assignments in (None, [{**p, "group": f"{p['cell']}-{i % 50}"} if i else p for i, p in enumerate(people())]):
        found = run(assignments=assignments, assignment_unit="group")
        assert found["claim"] == "association_only" and "groups_not_recorded" in found["blocked_by"]
        assert (found["groups"], found["interval_95"], found["smallest_effect_it_could_find"]) == (None, None, None)
        assert found["difference"] == 0.3

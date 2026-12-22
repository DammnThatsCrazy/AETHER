"""C1 temporal wiring: the exploration time coordinate reaches projections.

Both Exploration composition paths used to build ``ProjectionRequest`` without
``timeRange``, so an "as of" exploration reached Temporal 360 with no instant
and was answered as known-now. These tests pin the mapping and its effect.
"""

from __future__ import annotations

import pytest

from exploration_fakes import context


def _ctx(mode: str, **temporal):
    built = context("temporal360", temporal_mode=mode)
    return built.model_copy(update={"temporal": built.temporal.model_copy(update=temporal)})


def test_as_of_maps_to_the_knowledge_cutoff():
    from journeys.exploration.projection_time import projection_time_range_for

    rng = projection_time_range_for(_ctx("as_of", as_of="2026-08-08T10:18:00Z"))
    assert (rng.from_, rng.to, rng.timezone) == ("2026-08-08T10:18:00Z", None, "UTC")


def test_compare_carries_baseline_and_target():
    from journeys.exploration.projection_time import projection_time_range_for

    rng = projection_time_range_for(_ctx("compare", as_of="2026-08-08T00:00:00Z", compare_to="2026-08-15T00:00:00Z"))
    assert (rng.from_, rng.to) == ("2026-08-08T00:00:00Z", "2026-08-15T00:00:00Z")


def test_instant_window_maps_and_local_date_window_does_not_guess_a_zone():
    from journeys.exploration.projection_time import projection_time_range_for

    instant = {"kind": "instant", "start": "2026-08-01T00:00:00Z", "endExclusive": "2026-09-01T00:00:00Z"}
    rng = projection_time_range_for(_ctx("window", range=instant))
    assert (rng.from_, rng.to) == ("2026-08-01T00:00:00Z", "2026-09-01T00:00:00Z")
    local = {"kind": "local_date", "startDate": "2026-08-01", "endDateExclusive": "2026-09-01",
             "timeZone": "America/New_York"}
    assert projection_time_range_for(_ctx("window", range=local)) is None
    assert projection_time_range_for(_ctx("window")) is None


def test_temporal360_answers_known_then_for_an_exploration_as_of():
    from graph.temporal360.provider import _resolve_anchor
    from journeys.exploration.projection_time import projection_time_range_for

    rng = projection_time_range_for(_ctx("as_of", as_of="2026-08-08T10:18:00Z"))
    anchor = _resolve_anchor("as_of", rng)
    assert anchor.engine_mode == "KNOWN_THEN" and anchor.degraded is False
    assert anchor.as_of == "2026-08-08T10:18:00Z"
    # Without the mapping the same exploration degraded to known-now.
    assert _resolve_anchor("as_of", None).degraded is True


@pytest.mark.asyncio
async def test_session_composition_sends_the_time_range(monkeypatch):
    from journeys.exploration import service

    sent = {}

    class _Runtime:
        def available_projection_ids(self):
            return {"temporal360"}

        async def execute_projection(self, request, **_):
            sent["request"] = request
            raise RuntimeError("stop after capture")

    monkeypatch.setattr(service, "runtime", _Runtime())
    await service._compose_projection(_ctx("as_of", as_of="2026-08-08T10:18:00Z"), "t1")
    assert sent["request"].timeRange.from_ == "2026-08-08T10:18:00Z"

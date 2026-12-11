"""Tenant Markov training: the persisted chain, its states and its coverage."""

from __future__ import annotations

import pytest

from journeys.measurement.engine import markov_training
from journeys.measurement.engine.algorithmic_attribution import (
    _MIN_CONVERTING_JOURNEYS,
    MarkovAttributionModel,
)
from journeys.measurement.engine.markov_training import (
    MarkovModelRepository,
    load_trained_model,
    train_tenant_markov,
    training_coverage,
)
from value.attribution.models import Touchpoint
from value.attribution.resolver import AttributionResolver


class _Journeys:
    def __init__(self, rows):
        self.rows = rows
        self.limits: list[int] = []

    async def list_current(self, tenant_id, *, limit):
        self.limits.append(limit)
        return list(self.rows)


def _journey(tenant, channels, converted, *, after=()):
    row = {
        "tenant_id": tenant,
        "channel_sequence": list(channels) + list(after),
        "conversion_ids": ["conv-x"] if converted else [],
    }
    if converted:
        row["conversion_channel_sequence"] = list(channels)
    return row


def _rows(tenant, converting=_MIN_CONVERTING_JOURNEYS, null=200):
    rows = [_journey(tenant, ["paid_search", "email"], True) for _ in range(converting)]
    rows += [_journey(tenant, ["social"], False) for _ in range(null)]
    return rows


@pytest.mark.asyncio
async def test_training_on_enough_converting_journeys_persists_a_versioned_chain():
    repo = MarkovModelRepository()
    record = await train_tenant_markov("t-mk-1", journeys=_Journeys(_rows("t-mk-1")), repository=repo)
    assert record["state"] == "trained"
    assert record["converting_journeys"] == _MIN_CONVERTING_JOURNEYS
    assert record["null_journeys"] == 200
    assert record["model_version"].startswith("markov-")
    assert set(record["channels"]) == {"paid_search", "email", "social"}
    assert record["removal_effects"]["social"] < record["removal_effects"]["email"]
    assert abs(sum(record["removal_effects"].values()) - 1.0) < 1e-6

    model, stored = await load_trained_model("t-mk-1", repository=repo)
    assert model.trained and stored["model_version"] == record["model_version"]
    again = await train_tenant_markov("t-mk-1", journeys=_Journeys(_rows("t-mk-1")), repository=repo)
    assert again["model_version"] == record["model_version"]


@pytest.mark.asyncio
async def test_too_few_converting_journeys_is_insufficient_data_and_not_loadable():
    repo = MarkovModelRepository()
    rows = _rows("t-mk-2", converting=_MIN_CONVERTING_JOURNEYS - 1)
    record = await train_tenant_markov("t-mk-2", journeys=_Journeys(rows), repository=repo)
    assert record["state"] == "insufficient_data"
    assert record["removal_effects"] == {}
    with pytest.raises(ValueError, match="markov_model_not_trained"):
        await load_trained_model("t-mk-2", repository=repo)


@pytest.mark.asyncio
async def test_a_read_past_the_bound_is_source_truncated(monkeypatch):
    monkeypatch.setattr(markov_training, "MAX_TRAINING_JOURNEYS", 1_100)
    repo = MarkovModelRepository()
    source = _Journeys(_rows("t-mk-3", null=101))
    record = await train_tenant_markov("t-mk-3", journeys=source, repository=repo)
    assert source.limits == [1_101]
    assert record["state"] == "source_truncated"
    with pytest.raises(ValueError, match="markov_model_not_trained"):
        await load_trained_model("t-mk-3", repository=repo)


@pytest.mark.asyncio
async def test_a_journey_from_another_tenant_fails_the_training():
    rows = _rows("t-mk-4") + [_journey("t-other", ["email"], True)]
    with pytest.raises(ValueError, match="crossed the tenant scope"):
        await train_tenant_markov("t-mk-4", journeys=_Journeys(rows), repository=MarkovModelRepository())


@pytest.mark.asyncio
async def test_compiler_labels_train_on_their_channel():
    rows = [_journey("t-mk-5", ["paid_search:google", "paid_search:bing", "email:crm"], True)
            for _ in range(_MIN_CONVERTING_JOURNEYS)]
    record = await train_tenant_markov("t-mk-5", journeys=_Journeys(rows), repository=MarkovModelRepository())
    assert record["state"] == "trained"
    assert record["channels"] == ["email", "paid_search"]


@pytest.mark.asyncio
async def test_no_record_is_not_trained():
    with pytest.raises(ValueError, match="markov_model_not_trained"):
        await load_trained_model("t-mk-none", repository=MarkovModelRepository())


def test_persisted_effects_rebuild_only_above_the_training_floor():
    effects = {"paid_search": 0.6, "email": 0.4}
    assert MarkovAttributionModel.from_removal_effects(
        effects, training_journey_count=_MIN_CONVERTING_JOURNEYS
    ).trained
    assert not MarkovAttributionModel.from_removal_effects(
        effects, training_journey_count=_MIN_CONVERTING_JOURNEYS - 1
    ).trained
    assert not MarkovAttributionModel.from_removal_effects(
        {"email": 3.0}, training_journey_count=_MIN_CONVERTING_JOURNEYS
    ).trained


def test_coverage_is_the_share_of_credited_touchpoints_the_chain_covers():
    model = MarkovAttributionModel.from_removal_effects(
        {"paid_search": 1.0}, training_journey_count=_MIN_CONVERTING_JOURNEYS
    )
    assert training_coverage(["paid_search", "paid_search"], model) == 1.0
    assert training_coverage(["paid_search", "email", "email"], model) == 0.3333
    assert training_coverage([], model) is None


@pytest.mark.asyncio
async def test_a_registered_trained_chain_attributes_by_removal_effect():
    model = MarkovAttributionModel.from_removal_effects(
        {"paid_search": 0.75, "email": 0.25}, training_journey_count=_MIN_CONVERTING_JOURNEYS
    )
    resolver = AttributionResolver()
    resolver.register_model(model)
    assert resolver.get_model("markov") is model
    result = await model.attribute(
        [Touchpoint(channel="paid_search", source="google"), Touchpoint(channel="email", source="crm")]
    )
    assert result.model_used == "markov"
    assert [round(c.weight, 4) for c in result.credits] == [0.75, 0.25]
    empty = await model.attribute([])
    assert empty.model_used == "markov" and empty.credits == []


@pytest.mark.asyncio
async def test_converting_paths_end_at_the_conversion():
    """A post-purchase channel never trains as part of the path to the purchase."""
    rows = [_journey("t-mk-b", ["paid_search"], True, after=["email"])
            for _ in range(_MIN_CONVERTING_JOURNEYS)]
    rows += [_journey("t-mk-b", ["social"], False) for _ in range(200)]
    record = await train_tenant_markov("t-mk-b", journeys=_Journeys(rows), repository=MarkovModelRepository())
    assert record["state"] == "trained"
    assert "email" not in record["channels"]
    assert record["unbounded_converting_journeys"] == 0


@pytest.mark.asyncio
async def test_converted_versions_without_a_bounded_sequence_are_left_out():
    rows = _rows("t-mk-u")
    legacy = {"tenant_id": "t-mk-u", "channel_sequence": ["paid_search", "email"],
              "conversion_ids": ["conv-legacy"]}
    rows += [dict(legacy) for _ in range(5)]
    record = await train_tenant_markov("t-mk-u", journeys=_Journeys(rows), repository=MarkovModelRepository())
    assert record["converting_journeys"] == _MIN_CONVERTING_JOURNEYS
    assert record["unbounded_converting_journeys"] == 5


@pytest.mark.asyncio
async def test_overlong_paths_are_left_out_not_truncated():
    """A truncated prefix would carry the conversion without the channels nearest it."""
    long_path = ["paid_search", "social"] * 40 + ["email"]
    rows = _rows("t-mk-l")
    rows += [_journey("t-mk-l", long_path, True) for _ in range(3)]
    rows += [_journey("t-mk-l", long_path, False) for _ in range(2)]
    record = await train_tenant_markov("t-mk-l", journeys=_Journeys(rows), repository=MarkovModelRepository())
    assert record["converting_journeys"] == _MIN_CONVERTING_JOURNEYS
    assert record["null_journeys"] == 200
    assert record["overlong_journeys"] == 5

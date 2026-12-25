"""What is known about the models agents ran on, by exact ID and over time (WO-64, WO-65)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from intelligence.model_governance import observed_models as om
from repositories.repos import reset_in_memory_stores

HUB = json.loads((Path(__file__).parents[1] / "fixtures/model_catalog/hub-2026-12-20.json").read_text())
DAY = datetime(2026, 12, 20, tzinfo=timezone.utc)
QWEN = "Qwen/Qwen3-8B"


@pytest.fixture(autouse=True)
def _clean():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


@pytest.fixture
def catalog():
    return om.ObservedModelRepository()


async def _load(catalog, items=None, at=DAY, **kwargs):
    return await catalog.record([om.from_hub(i) for i in (items or HUB["items"])], namespace="huggingface", at=at, **kwargs)


@pytest.mark.asyncio
async def test_the_fifteen_supplied_records_load_once(catalog):
    first = await _load(catalog)
    assert first["added"] == 15 and (await _load(catalog))["unchanged"] == 15
    entry = await catalog.lookup("huggingface", QWEN, at=DAY)
    assert entry["state"] == "matched" and entry["revision"] == "b968826d9c46dd6066d109eabc6255188de91218"
    assert entry["parents"] == ["Qwen/Qwen3-8B-Base"] and entry["parent_relation"] == "finetune"


@pytest.mark.asyncio
async def test_a_field_the_source_left_out_stays_unknown(catalog):
    await _load(catalog)
    entry = await catalog.lookup("huggingface", "xai-org/grok-1", at=DAY)
    assert entry["parents"] is None and "parents" in entry["unknown"]
    mistral = await catalog.lookup("huggingface", "mistralai/Mistral-7B-Instruct-v0.3", at=DAY)
    assert mistral["task"] is None and "task" in mistral["unknown"]


@pytest.mark.asyncio
async def test_a_new_revision_does_not_change_what_an_older_day_says(catalog):
    await _load(catalog)
    item = next(i for i in HUB["items"] if i["id"] == QWEN)
    later = DAY + timedelta(days=3)
    out = await _load(catalog, [{**item, "sha": "f" * 40, "license": "other"}], at=later)
    assert out["changed"] == 1
    assert (await catalog.lookup("huggingface", QWEN, at=DAY + timedelta(days=1)))["license"] == "apache-2.0"
    assert (await catalog.lookup("huggingface", QWEN, at=later))["revision"] == "f" * 40
    # An older file that arrives late changes nothing.
    assert (await _load(catalog, [item], at=DAY + timedelta(days=1)))["out_of_date"] == 1
    assert (await catalog.lookup("huggingface", QWEN, at=later))["license"] == "other"


@pytest.mark.asyncio
async def test_before_the_first_record_nothing_is_claimed(catalog):
    await _load(catalog)
    assert (await catalog.lookup("huggingface", QWEN, at=DAY - timedelta(days=1)))["state"] == "unknown"


@pytest.mark.asyncio
async def test_a_removed_model_is_closed_only_by_a_complete_list(catalog):
    await _load(catalog)
    later = DAY + timedelta(days=1)
    await _load(catalog, HUB["items"][1:], at=later)
    assert (await catalog.lookup("huggingface", QWEN, at=later))["state"] == "matched"
    out = await _load(catalog, HUB["items"][1:], at=later + timedelta(days=1), complete=True)
    assert out["removed"] == 1
    gone = await catalog.lookup("huggingface", QWEN, at=later + timedelta(days=2))
    assert gone["state"] == "removed" and gone["revision"]
    assert (await catalog.lookup("huggingface", QWEN, at=DAY))["state"] == "matched"


@pytest.mark.asyncio
async def test_a_hosted_name_points_at_the_listed_model_without_claiming_its_revision(catalog):
    await _load(catalog)
    hosted = await catalog.lookup("deepinfra", "meta-llama/llama-3.1-8b-instruct", at=DAY)
    assert hosted["state"] == "listed" and hosted["listed_model"] == "meta-llama/Llama-3.1-8B-Instruct"
    assert hosted["revision"] is None
    # The same name at a provider that does not list it is not that model.
    assert (await catalog.lookup("somebody-else", "meta-llama/llama-3.1-8b-instruct", at=DAY))["state"] == "unknown"


@pytest.mark.asyncio
async def test_a_private_model_is_seen_by_its_own_workspace_only(catalog):
    private = om.ObservedModel(external_id="acme-support-7b", revision="r1", license="proprietary")
    await catalog.record([private], namespace="tenant_manifest", at=DAY, tenant_id="acme")
    assert (await catalog.lookup("tenant_manifest", "acme-support-7b", at=DAY, tenant_id="acme"))["state"] == "matched"
    for other in (None, "rival"):
        assert (await catalog.lookup("tenant_manifest", "acme-support-7b", at=DAY, tenant_id=other))["state"] == "unknown"


def test_a_catalog_entry_makes_no_model_usable():
    from shared.model_governance import generated_model_registry

    assert QWEN not in Path(generated_model_registry.__file__).read_text()
    source = Path(om.__file__).read_text()
    assert "model_runtime" not in source and "credentials" not in source


@pytest.mark.asyncio
async def test_refresh_keeps_the_last_good_record_through_an_outage(catalog):
    await _load(catalog)

    async def fetch(model_id):
        if model_id == QWEN:
            raise ConnectionError("hub")
        return {"id": model_id, "sha": "a" * 40, "author": "xai-org", "gated": False, "cardData": {"license": "mit"}}

    later = DAY + timedelta(days=1)
    out = await om.refresh_hub([QWEN, "xai-org/grok-1"], fetch=fetch, repo=catalog, at=later)
    assert out["failed"] == 1 and out["changed"] == 1
    assert (await catalog.lookup("huggingface", QWEN, at=later))["state"] == "matched"
    assert (await catalog.lookup("huggingface", "xai-org/grok-1", at=later))["license"] == "mit"


@pytest.mark.asyncio
async def test_a_renamed_model_keeps_its_old_name_pointing_at_the_new_one(catalog):
    async def fetch(_model_id):
        return {"id": "new-org/model", "sha": "b" * 40, "gated": False}

    await om.refresh_hub(["old-org/model"], fetch=fetch, repo=catalog, at=DAY)
    old = await catalog.lookup("huggingface", "old-org/model", at=DAY)
    assert old["state"] == "listed" and old["listed_model"] == "new-org/model"
    assert (await catalog.lookup("huggingface", "new-org/model", at=DAY))["revision"] == "b" * 40


@pytest.mark.asyncio
async def test_a_model_renamed_twice_points_only_at_its_newest_name(catalog):
    async def named(new, at):
        async def fetch(_model_id):
            return {"id": new}

        await om.refresh_hub(["org/original"], fetch=fetch, repo=catalog, at=at)

    later = DAY + timedelta(days=1)
    await named("org/middle", DAY)
    await named("org/current", later)
    now, then = [await catalog.lookup("huggingface", "org/original", at=at) for at in (later, DAY)]
    assert (now["state"], now["listed_model"]) == ("listed", "org/current")
    assert (then["state"], then["listed_model"]) == ("listed", "org/middle")
    await named("org/middle", later + timedelta(days=1))
    assert (await catalog.lookup("huggingface", "org/original", at=later + timedelta(days=1)))["listed_model"] == "org/middle"


def test_the_refresh_worker_is_off_until_models_are_named():
    from config.settings import settings
    from workers.runtime.roles import ROLE_TO_SPEC_NAMES
    from workers.runtime.specs import build_worker_specs

    assert "observed_model_refresh" in ROLE_TO_SPEC_NAMES["maintenance"]
    spec = next(s for s in build_worker_specs(registry=None, settings=settings) if s.name == "observed_model_refresh")
    assert spec.enabled() is False

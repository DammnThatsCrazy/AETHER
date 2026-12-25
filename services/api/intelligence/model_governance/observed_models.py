"""What is known about the models agents ran on: exact IDs, revisions and licences, over time.

This is a record of models seen in the world, kept apart from the governed model
registry (``packages/shared/contracts/model-registry.json``). An entry here makes no
model selectable, spends nothing and grants no access.

Rows are only ever added: a change or a removal is a new row with its own
``valid_from``, so a question about an older day keeps its older answer. A field the
source did not give stays unknown. A hosted name (``deepinfra`` calls it
``meta-llama/llama-3.1-8b-instruct``) points at the model its provider listing names,
and never claims which revision was served.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from shared.agents.pause import paused
from typing import Any, Awaitable, Callable, Iterable, Optional

from repositories.repos import BaseRepository
from shared.logger.logger import get_logger, metrics
from shared.temporal.instant import coerce_utc_lenient

logger = get_logger("aether.observed_models")

HUB = "huggingface"
#: Vendors whose own model list can be read with the key the platform already uses.
VENDORS = {"openai": ("https://api.openai.com/v1/models", "OPENAI_API_KEY"),
           "anthropic": ("https://api.anthropic.com/v1/models?limit=1000", "ANTHROPIC_API_KEY")}
#: Rows that say which model lists a file. A namespace that nobody can write as their own.
_FILES = "file:sha256"
_PLATFORM = "platform"
_HUB_ID = re.compile(r"[\w.-]+/[\w.-]+")
_HUB_FIELDS = ("sha", "author", "gated", "lastModified", "pipeline_tag", "cardData", "inferenceProviderMapping")
_FACTS = ("revision", "author", "license", "gated", "task", "parents", "parent_relation", "modified_at", "files")
_PAGE = 500
REFRESH_SECONDS = 86_400.0


@dataclass(frozen=True)
class ObservedModel:
    external_id: str
    revision: Optional[str] = None
    author: Optional[str] = None
    license: Optional[str] = None
    gated: Any = None
    task: Optional[str] = None
    parents: Optional[list[str]] = None
    parent_relation: Optional[str] = None
    modified_at: Optional[str] = None
    #: ``[file name, "sha256:…"]`` of each weight file, when the source gives digests.
    files: Optional[list[list[str]]] = None
    #: ``(provider, the provider's own name for it)``; ``None`` when the source did not say.
    hosted_as: Optional[list[tuple[str, str]]] = None


def _texts(value: Any) -> Optional[list[str]]:
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [v for v in values if isinstance(v, str)] or None


def from_hub(item: dict[str, Any]) -> ObservedModel:
    """One Hugging Face model, as its API or a saved export describes it."""
    card = item.get("cardData") or {}
    parents = item.get("baseModels")
    hosted = item.get("inferenceProviders")
    mapping = item.get("inferenceProviderMapping")
    if hosted is None and isinstance(mapping, dict):
        hosted = [{"provider": provider, **listing} for provider, listing in mapping.items()]
    files = [[f["rfilename"], "sha256:" + f["lfs"]["sha256"]] for f in item.get("siblings") or []
             if isinstance(f.get("lfs"), dict) and f["lfs"].get("sha256")]
    return ObservedModel(
        external_id=item["id"],
        files=sorted(files) or None,
        revision=item.get("sha"),
        author=item.get("author"),
        license=item.get("license") or (_texts(card.get("license")) or [None])[0],
        gated=item.get("gated"),
        task=item.get("pipelineTag") or item.get("pipeline_tag"),
        parents=[p["id"] for p in parents] if parents else _texts(card.get("base_model")),
        parent_relation=item.get("baseModelRelation") or card.get("base_model_relation"),
        modified_at=item.get("lastModified"),
        hosted_as=None if hosted is None else sorted(
            (h["provider"], h["providerId"]) for h in hosted if h.get("status") == "live" and h.get("providerId")),
    )


def from_vendor_list(body: dict[str, Any]) -> list[ObservedModel]:
    """A vendor's answer to ``GET /models``. It gives names and dates; the rest stays unknown."""
    out = []
    for item in body.get("data") or []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            continue
        created = item.get("created_at") or item.get("created")
        if isinstance(created, (int, float)):
            created = datetime.fromtimestamp(created, tz=timezone.utc).isoformat()
        out.append(ObservedModel(external_id=item["id"], author=item.get("owned_by"), modified_at=created))
    return out


def _content(row: dict[str, Any]) -> str:
    return json.dumps({k: row.get(k) for k in (*_FACTS, "removed")}, sort_keys=True)


def _utc(at: datetime) -> datetime:
    if at.tzinfo is None:
        raise ValueError("a model record needs a time with its time zone")
    return at.astimezone(timezone.utc)


class ObservedModelRepository(BaseRepository):
    def __init__(self) -> None:
        super().__init__("observed_model_history")

    async def _all(self, filters: dict[str, Any]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        while True:
            page = await self.find_many(filters=filters, limit=_PAGE, offset=len(rows))
            rows.extend(page)
            if len(page) < _PAGE:
                return rows

    @staticmethod
    def _latest(rows: Iterable[dict[str, Any]], at: Optional[datetime] = None) -> dict[tuple, dict[str, Any]]:
        """The row in force for each model, and for each hosted name's target."""
        latest: dict[tuple, dict[str, Any]] = {}
        for row in rows:
            since = coerce_utc_lenient(row["valid_from"])
            if at is not None and since > at:
                continue
            key = (row["external_id"], row.get("listed_model"))
            if key not in latest or since > coerce_utc_lenient(latest[key]["valid_from"]):
                latest[key] = row
        return latest

    async def _write(self, owner: str, current: Optional[dict[str, Any]], row: dict[str, Any], at: datetime) -> str:
        """Store ``row`` when it says something new; say what happened."""
        if current is not None:
            seen = coerce_utc_lenient(current["last_seen_at"])
            if _content(current) == _content(row):
                if at > seen:
                    await self.update(current["id"], {"tenant_id": owner, "last_seen_at": at.isoformat()})
                return "unchanged"
            if at <= seen:
                return "out_of_date"
        key = "\x1f".join([owner, row["namespace"], row["external_id"], row.get("listed_model") or "", at.isoformat()])
        stored = await self.insert_if_absent(
            hashlib.sha256(key.encode()).hexdigest(),
            {**row, "tenant_id": owner, "valid_from": at.isoformat(), "last_seen_at": at.isoformat()}, owner)
        if not stored:
            return "unchanged"
        return "removed" if row["removed"] else "added" if current is None or current["removed"] else "changed"

    async def record(self, models: Iterable[ObservedModel], *, namespace: str, at: datetime,
                     tenant_id: Optional[str] = None, complete: bool = False) -> dict[str, int]:
        """Save what a source said at ``at``. Only a ``complete`` list closes the models it leaves out."""
        models, at, owner = list(models), _utc(at), tenant_id or _PLATFORM
        if complete and not models:
            raise ValueError("an empty list cannot be complete: it would remove every model")
        known = self._latest(await self._all({"tenant_id": owner, "namespace": namespace}))
        out = dict.fromkeys(("added", "changed", "unchanged", "out_of_date", "removed"), 0)
        for model in models:
            facts = asdict(model)
            hosted = facts.pop("hosted_as")
            current = known.get((model.external_id, None))
            outcome = await self._write(owner, current, {**facts, "namespace": namespace, "removed": False}, at)
            out[outcome] += 1
            if model.files and outcome != "out_of_date":
                await self._record_files(owner, namespace, model, at)
            if hosted is not None and outcome != "out_of_date":
                await self._record_hosting(owner, namespace, model.external_id, hosted, at)
        if complete:
            listed = {m.external_id for m in models}
            for (external_id, target), row in known.items():
                if target is None and external_id not in listed and not row["removed"]:
                    out[await self.remove(namespace, external_id, at=at, tenant_id=tenant_id)] += 1
        return out

    async def _record_files(self, owner: str, namespace: str, model: ObservedModel, at: datetime) -> None:
        """Which revision holds each file. It stays true after the model moves on, so it is never changed."""
        for name, digest in model.files or []:
            key = "\x1f".join([_FILES, owner, digest, namespace, model.external_id, model.revision or "", name])
            await self.insert_if_absent(hashlib.sha256(key.encode()).hexdigest(), {
                "tenant_id": owner, "namespace": _FILES, "external_id": digest, "file_namespace": namespace,
                "file_model": model.external_id, "revision": model.revision, "file": name,
                "valid_from": at.isoformat()}, owner)

    async def find_file(self, digest: str, *, at: datetime, tenant_id: Optional[str] = None) -> dict[str, Any]:
        """The model revision that lists this exact file; several are all named and none is chosen."""
        at, nothing = _utc(at), {"namespace": None, "external_id": None, "revision": None, "file": None}
        rows = [row for owner in dict.fromkeys((tenant_id or _PLATFORM, _PLATFORM))
                for row in await self._all({"tenant_id": owner, "namespace": _FILES, "external_id": digest})
                if coerce_utc_lenient(row["valid_from"]) <= at]
        listed = {(r["file_namespace"], r["file_model"], r.get("revision")): r for r in rows}
        named = [{"namespace": space, "external_id": model, "revision": revision, "file": row["file"]}
                 for (space, model, revision), row in sorted(listed.items(), key=lambda kv: tuple(map(str, kv[0])))]
        if len(named) == 1:
            return {"state": "matched", **named[0], "also_listed_by": []}
        return {"state": "ambiguous" if named else "not_listed", **nothing, "also_listed_by": named[:20]}

    async def _record_hosting(self, owner: str, namespace: str, model_id: str, hosted: list, at: datetime) -> None:
        names = {tuple(h) for h in hosted}
        rows = await self._all({"tenant_id": owner, "listed_namespace": namespace, "listed_model": model_id})
        # The namespace's own rows are old names of a renamed model, not provider listings.
        current = {(r["namespace"], r["external_id"]): r for provider in {r["namespace"] for r in rows} - {namespace}
                   for r in self._latest(x for x in rows if x["namespace"] == provider).values()}
        for provider, name in names | set(current):
            row = current.get((provider, name))
            if (provider, name) in names or not row["removed"]:
                await self._write(owner, row, {
                    "namespace": provider, "external_id": name, "listed_namespace": namespace,
                    "listed_model": model_id, "removed": (provider, name) not in names}, at)

    async def remove(self, namespace: str, external_id: str, *, at: datetime, tenant_id: Optional[str] = None) -> str:
        """Note that the source no longer lists a model. What was known about it is kept."""
        owner = tenant_id or _PLATFORM
        rows = await self._all({"tenant_id": owner, "namespace": namespace, "external_id": external_id})
        current = self._latest(rows).get((external_id, None))
        if current is None or current["removed"]:
            return "unchanged"
        row = {k: current.get(k) for k in ("namespace", "external_id", *_FACTS)}
        return await self._write(owner, current, {**row, "removed": True}, _utc(at))

    async def rename(self, namespace: str, old_id: str, new_id: str, *, at: datetime) -> None:
        """Keep the old name pointing at the model's new one, and only at that."""
        at = _utc(at)
        latest = self._latest(await self._all({"tenant_id": _PLATFORM, "namespace": namespace, "external_id": old_id}))
        for target in {target for _, target in latest if target is not None} | {new_id}:
            row = latest.get((old_id, target))
            if target == new_id or row["listed_namespace"] == namespace and not row["removed"]:
                await self._write(_PLATFORM, row, {
                    "namespace": namespace, "external_id": old_id, "listed_namespace": namespace,
                    "listed_model": target, "removed": target != new_id}, at)
        await self.remove(namespace, old_id, at=at)

    async def lookup(self, namespace: str, external_id: str, *, at: datetime,
                     tenant_id: Optional[str] = None) -> dict[str, Any]:
        """What was known at ``at`` about this exact name, in this namespace.

        ``matched`` is the model itself, ``listed`` a name for another model, ``ambiguous`` a
        name that several models are listed under, ``removed`` one its source stopped listing.
        """
        for owner in dict.fromkeys((tenant_id or _PLATFORM, _PLATFORM)):
            found = self._latest(await self._all(
                {"tenant_id": owner, "namespace": namespace, "external_id": external_id}), _utc(at))
            if not found:
                continue
            model = found.pop((external_id, None), None)
            names = [r for r in found.values() if not r["removed"]]
            if model is not None and not model["removed"]:
                return self._answer("matched", model)
            if names:
                row = names[0] if len(names) == 1 else {**names[0], "listed_model": None}
                return self._answer("listed" if len(names) == 1 else "ambiguous", row)
            return self._answer("removed", model or next(iter(found.values())))
        return self._answer("unknown", {})

    @staticmethod
    def _answer(state: str, row: dict[str, Any]) -> dict[str, Any]:
        facts = {name: row.get(name) for name in _FACTS}
        return {"state": state, "listed_model": row.get("listed_model"), **facts,
                "unknown": [name for name, value in facts.items() if value is None],
                "valid_from": row.get("valid_from"), "last_seen_at": row.get("last_seen_at")}


async def fetch_hub_model(model_id: str) -> Optional[dict[str, Any]]:
    """One public model's description, never its weights; ``None`` when the Hub says it is gone."""
    import httpx

    async with httpx.AsyncClient(timeout=20, follow_redirects=True, max_redirects=3) as client:
        response = await client.get(f"https://huggingface.co/api/models/{model_id}",
                                    params=[("expand[]", field) for field in _HUB_FIELDS])
        if response.status_code == 404:
            return None
        response.raise_for_status()
        # The digests of the files come only with their own question.
        files = await client.get(f"https://huggingface.co/api/models/{model_id}", params={"blobs": "true"})
        files.raise_for_status()
    return {**response.json(), "siblings": files.json().get("siblings")}


async def fetch_vendor_list(vendor: str) -> dict[str, Any]:
    """The names a vendor offers this platform's own key."""
    import os

    import httpx

    url, variable = VENDORS[vendor]
    key = os.getenv(variable, "")
    if not key:
        raise ValueError(f"{variable} is not set")
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"} if vendor == "anthropic" else {
        "Authorization": f"Bearer {key}"}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.json()


async def refresh_vendors(vendors: Iterable[str], *, repo: Optional[ObservedModelRepository] = None,
                          fetch: Callable[[str], Awaitable[dict]] = fetch_vendor_list,
                          at: Optional[datetime] = None) -> dict[str, int]:
    """Read each vendor's whole list; one that cannot be read keeps its last good one."""
    repo, at = repo or ObservedModelRepository(), at or datetime.now(timezone.utc)
    out = dict.fromkeys(("added", "changed", "unchanged", "out_of_date", "removed", "failed"), 0)
    for vendor in dict.fromkeys(vendors):
        try:
            body = await fetch(vendor)
            whole = not body.get("has_more")
            for name, count in (await repo.record(from_vendor_list(body), namespace=vendor, at=at, complete=whole)).items():
                out[name] += count
        except Exception as exc:  # noqa: BLE001 - one vendor must not stop the others
            logger.warning("the model list of %s could not be read: %s", vendor, type(exc).__name__)
            out["failed"] += 1
    for name, value in out.items():
        metrics.gauge(f"observed_models_vendor_{name}", value)
    return out


async def refresh_hub(model_ids: Iterable[str], *, fetch: Callable[[str], Awaitable[Optional[dict]]] = fetch_hub_model,
                      repo: Optional[ObservedModelRepository] = None, at: Optional[datetime] = None,
                      pause: float = 0.0) -> dict[str, int]:
    """Ask the Hub about the named public models only, one at a time.

    A model that cannot be read keeps its last good record.
    """
    repo, at = repo or ObservedModelRepository(), at or datetime.now(timezone.utc)
    out = dict.fromkeys(("added", "changed", "unchanged", "out_of_date", "removed", "failed"), 0)
    for model_id in dict.fromkeys(model_ids):
        try:
            if not _HUB_ID.fullmatch(model_id):
                raise ValueError("not a model ID of the form owner/name")
            item = await fetch(model_id)
            if item is None:
                out[await repo.remove(HUB, model_id, at=at)] += 1
            else:
                model = from_hub(item)
                for name, count in (await repo.record([model], namespace=HUB, at=at)).items():
                    out[name] += count
                if model.external_id != model_id:
                    await repo.rename(HUB, model_id, model.external_id, at=at)
        except Exception as exc:  # noqa: BLE001 - one model must not stop the others
            logger.warning("model %s could not be refreshed: %s", model_id, type(exc).__name__)
            out["failed"] += 1
        await asyncio.sleep(pause)
    for name, value in out.items():
        metrics.gauge(f"observed_models_refresh_{name}", value)
    return out


async def run_observed_model_refresh_loop(interval_seconds: float = REFRESH_SECONDS) -> None:
    from config.settings import settings

    while True:
        try:
            if not paused("enrichment"):
                logger.info("observed models: %s", await refresh_hub(settings.observed_models.hub_ids, pause=1.0))
                logger.info("vendor model lists: %s", await refresh_vendors(settings.observed_models.vendors))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one tick
            logger.warning("observed model refresh failed: %s", type(exc).__name__)
        await asyncio.sleep(interval_seconds)

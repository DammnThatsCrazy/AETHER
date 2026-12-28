"""Persisted lineage fold: snapshot and restore one tenant's engine state (C4).

The lineage engine folds every execution fact for a tenant. Before this, the
fold lived only in worker memory, so a restart refolded every fact; at a
million agents that is tens of millions of facts. A checkpoint stores the fold
so a restarted worker loads it and folds only what is new.

* **Safe encoding.** A tagged JSON codec rebuilds only an explicit allowlist
  of engine classes (``Edge``, ``Link``, ``Resolution``, ``_Node``, ``_Run``,
  ``RunTrail``, ``AuthorityRecord``, ``PrincipalBinding``). Nothing is unpickled, so a
  tampered object can at worst fail to load, never run code.
* **Checksummed storage.** The payload goes through ``StorageManager``
  (resource ``agent_lineage_fold_checkpoints``, zstd), whose hydrate verifies the
  sha256. The latest checkpoint per tenant is indexed in
  ``agent_lineage_fold_checkpoints``.
* **Invalidation.** A checkpoint loads only when its projection version,
  erasure generation and alias key all match the current ones. An erasure
  bumps the generation and also deletes the tenant's checkpoint objects, since
  they hold subject references.
* **Per-branch index.** The manifest records, per lineage root, the number of
  agents and a digest of the branch, so an operator (or a later partial
  restore) can see which branches changed between checkpoints.

When storage externalization is disabled, saving is a no-op and every restart
rebuilds, which is the previous behaviour.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
from itertools import islice
from collections.abc import Iterator
from collections import defaultdict
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.common import utc_now
from shared.logger.logger import get_logger

from .config import PROJECTION_VERSION
from .engine import Edge, LineageEngine, Link, Resolution, _Node
from .evidence import AuthorityRecord, PrincipalBinding
from .trail import RunTrail, _Run

logger = get_logger("aether.agent_lineage.checkpoint")

RESOURCE_TYPE = "agent_lineage_fold_checkpoints"
CODEC_VERSION = 1
PARTITION_ENTRIES = 8192

_NAMED_TUPLES = {"Edge": Edge, "Link": Link, "Resolution": Resolution}
_DATACLASSES = {"AuthorityRecord": AuthorityRecord, "PrincipalBinding": PrincipalBinding}
_DEFAULT_FACTORIES = {"set": set, "int": int, "list": list, "dict": dict}
# Engine attributes rebuilt from the constructor, never restored.
_SKIP_ATTRS = frozenset({"tenant_id", "config"})


class CheckpointError(RuntimeError):
    """A checkpoint could not be encoded or decoded safely."""


# ── codec ───────────────────────────────────────────────────────────────────

def _enc(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return {"$f": repr(value)}
        return value
    if isinstance(value, _Node):
        return {"$node": {slot: _enc(getattr(value, slot)) for slot in value.set_slots()}}
    if isinstance(value, _Run):
        return {"$run": {slot: _enc(getattr(value, slot)) for slot in _Run.__slots__}}
    if isinstance(value, RunTrail):
        return {"$trail": {name: _enc(item) for name, item in vars(value).items()}}
    name = type(value).__name__
    if isinstance(value, tuple) and name in _NAMED_TUPLES and hasattr(value, "_fields"):
        return {"$nt": name, "v": [_enc(item) for item in value]}
    if dataclasses.is_dataclass(value) and name in _DATACLASSES:
        return {"$dc": name, "v": {f.name: _enc(getattr(value, f.name))
                                   for f in dataclasses.fields(value)}}
    if isinstance(value, defaultdict):
        factory = value.default_factory
        factory_name = next((k for k, v in _DEFAULT_FACTORIES.items() if v is factory), None)
        if factory_name is None:
            raise CheckpointError(f"unsupported defaultdict factory {factory!r}")
        return {"$dd": factory_name, "v": [[_enc(k), _enc(v)] for k, v in value.items()]}
    if isinstance(value, dict):
        return {"$d": [[_enc(k), _enc(v)] for k, v in value.items()]}
    if isinstance(value, frozenset):
        return {"$fs": [_enc(item) for item in value]}
    if isinstance(value, set):
        return {"$s": [_enc(item) for item in value]}
    if isinstance(value, tuple):
        return {"$t": [_enc(item) for item in value]}
    if isinstance(value, list):
        return [_enc(item) for item in value]
    raise CheckpointError(f"unsupported value type {name!r}")


def _dec(value: Any) -> Any:
    if isinstance(value, list):
        return [_dec(item) for item in value]
    if not isinstance(value, dict):
        return value
    if len(value) == 1:
        (tag, body), = value.items()
        if tag == "$f":
            return float(body)
        if tag == "$d":
            return {_dec(k): _dec(v) for k, v in body}
        if tag == "$s":
            return {_dec(item) for item in body}
        if tag == "$fs":
            return frozenset(_dec(item) for item in body)
        if tag == "$t":
            return tuple(_dec(item) for item in body)
        if tag == "$node":
            node = _Node(str(body["agent_id"]))
            for slot in _Node.__slots__:
                if slot in body:
                    setattr(node, slot, _dec(body[slot]))
            return node
        if tag == "$run":
            run = _Run(str(body["run_id"]))
            for slot in _Run.__slots__:
                if slot in body:
                    setattr(run, slot, _dec(body[slot]))
            return run
        if tag == "$trail":
            trail = RunTrail()
            for name, item in body.items():
                if hasattr(trail, name):
                    setattr(trail, name, _dec(item))
            if "children_of" not in body:  # checkpoint written before the index existed
                for run_id, run in trail.runs.items():
                    for parent in run.parents:
                        trail.children_of[parent].add(run_id)
            return trail
    tag = next(iter(value), None)
    if tag == "$nt":
        cls = _NAMED_TUPLES.get(value["$nt"])
        if cls is None:
            raise CheckpointError(f"unknown named tuple {value['$nt']!r}")
        return cls(*[_dec(item) for item in value["v"]])
    if tag == "$dc":
        cls = _DATACLASSES.get(value["$dc"])
        if cls is None:
            raise CheckpointError(f"unknown dataclass {value['$dc']!r}")
        return cls(**{k: _dec(v) for k, v in value["v"].items()})
    if tag == "$dd":
        factory = _DEFAULT_FACTORIES.get(value["$dd"])
        if factory is None:
            raise CheckpointError(f"unknown defaultdict factory {value['$dd']!r}")
        out: defaultdict = defaultdict(factory)
        for k, v in value["v"]:
            out[_dec(k)] = _dec(v)
        return out
    raise CheckpointError(f"unrecognised encoded object with keys {sorted(value)[:3]}")


def _branch_index(engine: LineageEngine) -> dict[str, dict[str, Any]]:
    """Agents per lineage root and a digest of each branch's membership."""
    members: dict[str, list[str]] = defaultdict(list)
    for agent, resolution in engine._res.items():  # noqa: SLF001 - same package
        members[resolution.root].append(agent)
    index = {}
    for root, agents in members.items():
        agents.sort()
        digest = hashlib.sha256("\n".join(agents).encode()).hexdigest()[:16]
        index[root] = {"agents": len(agents), "digest": digest}
    return index


def snapshot(engine: LineageEngine) -> dict[str, Any]:
    """The engine's fold as a JSON-safe document."""
    state = {name: _enc(value) for name, value in vars(engine).items() if name not in _SKIP_ATTRS}
    return {"codec_version": CODEC_VERSION, "projection_version": PROJECTION_VERSION,
            "tenant_id": engine.tenant_id, "state": state}


def restore(document: dict[str, Any], engine: LineageEngine) -> LineageEngine:
    """Load a snapshot into a freshly constructed engine for the same tenant."""
    if document.get("codec_version") != CODEC_VERSION:
        raise CheckpointError("checkpoint codec version mismatch")
    if document.get("projection_version") != PROJECTION_VERSION:
        raise CheckpointError("checkpoint projection version mismatch")
    if document.get("tenant_id") != engine.tenant_id:
        raise CheckpointError("checkpoint belongs to another tenant")
    for name, encoded in (document.get("state") or {}).items():
        if name in _SKIP_ATTRS or not hasattr(engine, name):
            continue
        setattr(engine, name, _dec(encoded))
    return engine


def _dump(value: Any) -> str:
    return json.dumps(_enc(value), separators=(",", ":"))


def _write_mapping(out: io.StringIO, value: dict) -> None:
    """A dict / defaultdict written entry by entry, in exactly ``_enc``'s shape.

    The fold's large mappings (one entry per agent or run) are never built as one
    encoded tree, so peak memory stays near the size of the output, not a multiple.
    """
    if isinstance(value, defaultdict):
        factory = value.default_factory
        name = next((k for k, v in _DEFAULT_FACTORIES.items() if v is factory), None)
        if name is None:
            raise CheckpointError(f"unsupported defaultdict factory {factory!r}")
        out.write('{"$dd":' + json.dumps(name) + ',"v":[')
    else:
        out.write('{"$d":[')
    for index, (key, item) in enumerate(value.items()):
        if index:
            out.write(",")
        out.write("[" + _dump(key) + "," + _dump(item) + "]")
    out.write("]}")


def encode(engine: LineageEngine) -> bytes:
    """JSON bytes, identical to ``json.dumps(snapshot(engine))``; streamed per entry.

    The storage manager applies the policy codec (zstd).
    """
    out = io.StringIO()
    out.write('{"codec_version":' + json.dumps(CODEC_VERSION)
              + ',"projection_version":' + json.dumps(PROJECTION_VERSION)
              + ',"tenant_id":' + json.dumps(engine.tenant_id) + ',"state":{')
    first = True
    for name, value in vars(engine).items():
        if name in _SKIP_ATTRS:
            continue
        out.write(("" if first else ",") + json.dumps(name) + ":")
        first = False
        if isinstance(value, dict):
            _write_mapping(out, value)
        elif isinstance(value, RunTrail):
            out.write('{"$trail":{')
            for index, (attr, item) in enumerate(vars(value).items()):
                out.write(("," if index else "") + json.dumps(attr) + ":")
                if isinstance(item, dict):
                    _write_mapping(out, item)
                else:
                    out.write(_dump(item))
            out.write("}}")
        else:
            out.write(_dump(value))
    out.write("}}")
    return out.getvalue().encode()


def decode(payload: bytes, engine: LineageEngine) -> LineageEngine:
    return restore(json.loads(payload), engine)


# ── store ───────────────────────────────────────────────────────────────────

def _partitions(engine: LineageEngine) -> Iterator[bytes]:
    """Stream tagged mappings and sets in bounded batches, including the run trail.

    Small fields share a final metadata object. Each partition is independently
    checksummed by the storage manager. The index is published only after all
    writes succeed.
    """
    small = {}
    for prefix, owner in (("", engine), ("_trail.", engine._trail)):
        for name, value in vars(owner).items():
            if name in _SKIP_ATTRS or name == "_trail":
                continue
            path = prefix + name
            if not isinstance(value, (dict, set)) or len(value) <= PARTITION_ENTRIES:
                small[path] = _enc(value)
                continue
            entries = iter(value.items() if isinstance(value, dict) else value)
            for start in range(0, len(value), PARTITION_ENTRIES):
                batch = list(islice(entries, PARTITION_ENTRIES))
                yield json.dumps({"field": path, "offset": start, "total": len(value),
                                  "entries": _enc(batch)}, separators=(",", ":")).encode()
    yield json.dumps({"metadata": small}, separators=(",", ":")).encode()


def _apply_partition(engine: LineageEngine, part: dict, totals: dict[str, int]) -> None:
    def target(path: str) -> tuple[Any, str]:
        owner = engine._trail if path.startswith("_trail.") else engine
        name = path.removeprefix("_trail.")
        if name in _SKIP_ATTRS or name == "_trail" or name not in vars(owner):
            raise CheckpointError("unknown fold field")
        return owner, name

    if "metadata" in part:
        expected = {prefix + name for prefix, obj in (("", engine), ("_trail.", engine._trail))
                    for name in vars(obj) if name not in _SKIP_ATTRS and name != "_trail"}
        if set(part["metadata"]) | set(totals) != expected:
            raise CheckpointError("incomplete field inventory")
        for path, item in part["metadata"].items():
            owner, name = target(path)
            if path in totals:
                raise CheckpointError("duplicate fold field")
            setattr(owner, name, _dec(item))
        for path, total in totals.items():
            owner, name = target(path)
            if len(getattr(owner, name)) != total:
                raise CheckpointError("incomplete fold field")
        return
    path = part["field"]
    owner, name = target(path)
    collection = getattr(owner, name)
    if len(collection) != part["offset"] or totals.setdefault(path, part["total"]) != part["total"]:
        raise CheckpointError("fold partition mismatch")
    collection.update(_dec(part["entries"]))


class FoldCheckpointIndex(BaseRepository):
    """Latest checkpoint per tenant (table ``agent_lineage_fold_checkpoints``)."""

    def __init__(self) -> None:
        super().__init__("agent_lineage_fold_checkpoints")


class FoldCheckpointStore:
    """Save and load tenant fold checkpoints through the storage manager."""

    def __init__(self, manager: Any = None, index: Optional[FoldCheckpointIndex] = None) -> None:
        self._manager = manager
        self._index = index or FoldCheckpointIndex()

    def _storage(self) -> Any:
        if self._manager is None:
            from shared.storage.manager import StorageManager

            self._manager = StorageManager()
        return self._manager

    async def save(self, engine: LineageEngine, *, generation: int, alias_key: str,
                   facts_seen: int) -> Optional[dict[str, Any]]:
        """Persist the fold; returns the index row, or None when storage is off."""
        from shared.storage.manager import StoragePolicyViolationError

        partitioned = any(isinstance(v, (dict, set)) and len(v) > PARTITION_ENTRIES
                          for obj in (engine, engine._trail) for v in vars(obj).values())
        previous = await self._index.find_by_id(engine.tenant_id)
        descriptors = []
        try:
            for payload in (_partitions(engine) if partitioned else (encode(engine),)):
                descriptor = await self._storage().externalize(
                    RESOURCE_TYPE, engine.tenant_id, payload=payload,
                    lineage=(f"generation:{generation}",))
                descriptors.append(descriptor.to_dict())
        except BaseException as exc:
            await self._delete_object({"partitions": descriptors})
            if isinstance(exc, StoragePolicyViolationError):
                return None
            raise
        row = {
            "tenant_id": engine.tenant_id,
            "generation": generation,
            "alias_key": alias_key,
            "projection_version": PROJECTION_VERSION,
            "codec_version": CODEC_VERSION,
            "descriptor": None if partitioned else descriptors[0],
            "partitions": descriptors if partitioned else [],
            "partition_count": len(descriptors) if partitioned else 0,
            "facts_seen": facts_seen,
            "agents": len(engine._nodes),  # noqa: SLF001 - same package
            "branches": _branch_index(engine),
            "saved_at": utc_now().isoformat(),
        }
        try:
            if previous:
                await self._index.update(engine.tenant_id, row)
            else:
                await self._index.insert(engine.tenant_id, row)
        except Exception:
            # A transport error may occur after a commit. Only discard staged
            # objects when the index confirms they are not the current ones.
            current = await self._index.find_by_id(engine.tenant_id)
            if not current or (current.get("partitions") or [current.get("descriptor")]) != descriptors:
                await self._delete_object(row)
            raise
        if previous:
            await self._delete_object(previous)
        return row

    async def load(self, engine: LineageEngine, *, generation: int,
                   alias_key: str) -> Optional[LineageEngine]:
        """The tenant's checkpointed fold, or None when absent or not current."""
        from shared.storage.descriptor import StorageDescriptor

        row = await self._index.find_by_id(engine.tenant_id)
        if not row:
            return None
        if (row.get("generation") != generation or row.get("alias_key") != alias_key
                or row.get("projection_version") != PROJECTION_VERSION
                or row.get("codec_version") != CODEC_VERSION):
            return None
        try:
            async def read(raw: dict) -> bytes:
                descriptor = StorageDescriptor.from_dict(raw)
                if descriptor.tenant_id != engine.tenant_id or descriptor.resource_type != RESOURCE_TYPE:
                    raise CheckpointError("foreign fold partition")
                return await self._storage().hydrate(descriptor)

            if not row.get("partitions"):
                if row.get("partition_count"):
                    raise CheckpointError("missing partitions")
                return decode(await read(row["descriptor"]), engine)
            parts = row["partitions"]
            if len(parts) != row.get("partition_count") or len({part["locator"] for part in parts}) != len(parts):
                raise CheckpointError("incomplete manifest")
            candidate = LineageEngine(engine.tenant_id, engine.config)
            totals: dict[str, int] = {}
            for index, raw in enumerate(parts):
                part = json.loads(await read(raw))
                if ("metadata" in part) != (index == len(parts) - 1):
                    raise CheckpointError("missing or misplaced metadata")
                _apply_partition(candidate, part, totals)
            if len(candidate._nodes) != row["agents"]:
                raise CheckpointError("incomplete agent fold")
            return candidate
        except Exception as exc:  # noqa: BLE001 - a bad checkpoint means rebuild
            logger.warning("agent_lineage_checkpoint_unusable", extra={"error": type(exc).__name__})
            return None

    async def delete_tenant(self, tenant_id: str) -> int:
        """Remove the tenant's checkpoint (erasure: it holds subject refs)."""
        row = await self._index.find_by_id(tenant_id)
        if not row:
            return 0
        await self._delete_object(row)
        await self._index.delete(tenant_id)
        return 1

    async def status(self, tenant_id: str) -> Optional[dict[str, Any]]:
        row = await self._index.find_by_id(tenant_id)
        if not row:
            return None
        return {k: row.get(k) for k in ("generation", "projection_version", "facts_seen",
                                        "agents", "saved_at")} | {
            "branches": len(row.get("branches") or {})}

    async def _delete_object(self, row: dict[str, Any]) -> None:
        for raw in row.get("partitions") or [row.get("descriptor")]:
            locator = (raw or {}).get("locator")
            if not locator:
                continue
            try:
                self._storage().object_store.delete(locator)
            except Exception as exc:  # noqa: BLE001 - an orphan object is reported, not fatal
                logger.warning("agent_lineage_checkpoint_delete_failed",
                               extra={"error": type(exc).__name__})


__all__ = [
    "CheckpointError",
    "FoldCheckpointIndex",
    "FoldCheckpointStore",
    "RESOURCE_TYPE",
    "decode",
    "encode",
    "restore",
    "snapshot",
]

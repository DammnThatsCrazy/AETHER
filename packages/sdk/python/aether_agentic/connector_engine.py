"""Draft reviewable feed plans from OpenAPI documents and GraphQL introspection.

A schema describes shape, not meaning. The generator maps only unambiguous field
names and lists everything a person must confirm. It never contacts an address
found in a document and never proposes a write.
"""
from __future__ import annotations

import json
import re
from itertools import islice
from pathlib import Path

from aether_agentic.http_reads import _RESERVED
from aether_agentic.mcp_feed import STAGES, MCPFeed

_NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}")
_IDS = ("id", "execution_id", "event_id", "trade_id", "fill_id", "transfer_id", "transaction_id", "payment_id",
        "charge_id", "refund_id", "tx_hash", "transaction_hash", "txid", "hash", "signature", "uuid")
_TIMES = ("timestamp", "created_at", "created", "time", "at", "ts", "block_time", "block_timestamp", "observed_at",
          "executed_at", "trade_time", "occurred_at", "updated_at", "date_created")
_METRICS = ("amount", "price", "quantity", "size", "fee", "commission", "volume", "balance", "funding_rate", "notional",
            "realized_pnl", "unrealized_pnl", "gas_cost", "open_interest", "market_cap", "liquidity", "tvl", "leverage",
            "liquidation_price", "entry_price", "mark_price", "collateral", "debt", "margin_used", "net_flow", "value")
_UNITS = ("currency", "currency_code", "asset", "unit", "fee_currency", "token_symbol")
_CURSORS = ("next_cursor", "cursor", "next", "next_page_token", "end_cursor", "after")
_CURSOR_ARGS = ("cursor", "after", "page_token", "starting_after", "next_token", "next_cursor")
_WINDOWS = (("start_time", "end_time"), ("start", "end"), ("since", "until"), ("from", "to"),
            ("created_after", "created_before"), ("start_date", "end_date"), ("start_at", "end_at"))
_SENSITIVE = re.compile(r"private_?key|api_?key|secret|passw|mnemonic|seed_?phrase|credential|card_?number|"
                        r"bank_?account|access_?token|\b(?:pan|cvv|cvc|pin|ssn|iban)\b", re.I)


def _snake(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", value).lower()).strip("_")


def _segment(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def load_document(path: Path) -> dict:
    """Read a local JSON or YAML document. Remote references are never followed."""
    with path.open("rb") as file:
        body = file.read(33_554_433)
    if len(body) > 33_554_432:
        raise ValueError("document too large")
    if path.suffix.lower() in {".yaml", ".yml"}:
        import yaml
        data = yaml.safe_load(body)
    else:
        data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("expected a document object")
    return data


def _resolve(document: dict, node):
    """Follow only references inside this document."""
    for _ in range(16):
        if not isinstance(node, dict) or "$ref" not in node:
            return node if isinstance(node, dict) else {}
        ref = node["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise ValueError("bundle external references into one document")
        node = document
        for raw in ref[2:].split("/"):
            key = raw.replace("~1", "/").replace("~0", "~")
            if not isinstance(node, dict) or key not in node:
                raise ValueError("unresolved reference")
            node = node[key]
    raise ValueError("reference chain too long")


def schema_fields(document: dict, schema: dict) -> dict[str, dict]:
    """Scalar fields of the first record as JSON Pointers, without values or examples."""
    fields: dict[str, dict] = {}
    budget = 4000

    def visit(node, path, depth, refs):
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 7 or len(fields) >= 400:
            return
        ref = node.get("$ref") if isinstance(node, dict) else None
        if ref in refs:
            return
        if ref:
            refs = refs | {ref}
        node = _resolve(document, node)
        for keyword in ("allOf", "anyOf", "oneOf"):
            for branch in islice(node.get(keyword) or [], 16):
                visit(branch, path, depth, refs)
        kind = node.get("type")
        kinds = set(kind if isinstance(kind, list) else [kind]) - {None, "null"}
        properties = node.get("properties")
        if isinstance(properties, dict):
            for key, child in islice(properties.items(), 200):
                if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_.~/ -]{1,64}", key):
                    visit(child, f"{path}/{_segment(key)}", depth + 1, refs)
        elif isinstance(node.get("items"), dict):
            visit(node["items"], path + "/0", depth + 1, refs)
        elif path and kinds & {"string", "number", "integer", "boolean"}:
            fields.setdefault(path, {"type": sorted(kinds)[0], "format": node.get("format"),
                                     "enum": [v for v in node.get("enum") or [] if isinstance(v, str)][:50]})

    visit(schema, "", 0, frozenset())
    return fields


def _one(fields: dict, names: tuple[str, ...], *, depth: int = 1) -> str | None:
    """The highest-priority name, only when the record holds exactly one such field."""
    for name in names:
        hits = [path for path in fields if path.count("/") <= depth and _snake(path.rsplit("/", 1)[1]) == name]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    return None


def _chosen(fields: dict[str, dict], choices: dict | None) -> dict:
    """Apply names a person picked, only where the schema declares them."""
    choices = choices or {}
    if choices.keys() - {"rows", "id", "timestamp", "metrics"}:
        raise ValueError("choose rows, id, timestamp or metrics")
    rows = choices.get("rows")
    if rows is not None:
        prefix = rows + "/0/"
        nested = {p: s for p, s in fields.items() if p.startswith(prefix)}
        fields = nested or {p: s for p, s in fields.items() if p.startswith(rows + "/")}
        if not fields:
            raise ValueError("the response declares no records there")
    mapping = suggest_mapping(fields)
    if "rows" not in mapping:
        return mapping
    prefix = mapping["rows"] + ("/0" if mapping["shape"] == "list" else "")
    metrics = choices.get("metrics") or {}
    for path in [choices.get("id"), choices.get("timestamp"), *metrics.values()]:
        if path is not None and prefix + path not in fields:
            raise ValueError("choose a field declared on each record")
    for key in ("id", "timestamp"):
        if choices.get(key):
            mapping[key] = choices[key]
            mapping["confirm"] = [c for c in mapping["confirm"] if not c.startswith(key + ":")]
    if metrics:
        mapping["metrics"] = {**mapping["metrics"], **metrics}
        mapping["confirm"] = [c for c in mapping["confirm"] if not c.startswith("metrics:")] + [
            f"unit of {name}" for name in metrics]
    return mapping


def suggest_mapping(fields: dict[str, dict]) -> dict:
    """Choose one record shape and its unambiguous attributes. Report every open question."""
    groups: dict[str, dict] = {}
    for path, spec in fields.items():
        prefix, _, rest = path.partition("/0/")
        root, name = (prefix, "/" + rest) if rest else ("", path)
        shape = "list" if rest else "object"
        groups.setdefault((root, shape), {})[name] = spec
        if shape == "object" and path.count("/") > 1:
            wrapper, nested = path[1:].split("/", 1)
            groups.setdefault(("/" + wrapper, shape), {})["/" + nested] = spec
    ranked = []
    for (root, shape), group in groups.items():
        group = {k: v for k, v in group.items() if "/0/" not in k and not k.endswith("/0") and not _SENSITIVE.search(k)}
        # Relay edges hold each record under node.
        wrap = "/node" if group and all(k.startswith("/node/") or k == "/cursor" for k in group) else ""
        group = {k[len(wrap):]: v for k, v in group.items() if k.startswith(wrap)}
        metrics = {}
        for name in _METRICS:
            path = _one(group, (name,))
            if path is None:
                nested = [p for p in group if p.count("/") == 2 and _snake(p.split("/")[1]) == name
                          and _snake(p.split("/")[2]) in {"value", "amount", "size"}]
                path = nested[0] if len(nested) == 1 else None
            if path and group[path]["type"] in {"string", "number", "integer"}:
                metrics[name] = path
        found = {"id": _one(group, _IDS), "timestamp": _one(group, _TIMES)}
        ranked.append(((bool(found["id"]) + bool(found["timestamp"]), len(metrics), shape == "list"),
                       root, shape, group, metrics, found, wrap))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if not ranked:
        return {"confirm": ["record fields: the response declares none"]}
    best = ranked[0]
    confirm = []
    if len(ranked) > 1 and ranked[1][0] == best[0]:
        confirm.append("rows: more than one record list matches")
        return {"confirm": confirm, "candidates": [item[1] or "/" for item in ranked if item[0] == best[0]][:20]}
    _, root, shape, group, metrics, found, wrap = best
    result = {"rows": root, "shape": shape, "metrics": {k: wrap + v for k, v in metrics.items()},
              **{k: v and wrap + v for k, v in found.items()}}
    for key in ("id", "timestamp"):
        if not found[key]:
            confirm.append(f"{key}: no single matching field")
    if not metrics:
        confirm.append("metrics: no recognised amounts")
    units = {}
    for name, path in metrics.items():
        parent = path.rsplit("/", 1)[0]
        siblings = [f"{parent}/{key}" for key in group_keys(group, parent) if _snake(key) in (
            (f"{name}_currency", f"{name}_asset") + (_UNITS if parent or name not in {"quantity", "size", "leverage"} else ()))]
        if len(siblings) == 1:
            units[name] = wrap + siblings[0]
        confirm.append(f"unit of {name}" + (f": check {wrap + siblings[0]}" if len(siblings) == 1 else ""))
    if units:
        result["unit_candidates"] = units
    stage = _one(group, ("status", "state", "stage"))
    if stage:
        values = group[stage]["enum"]
        stages = {value: _snake(value) for value in values if _snake(value) in STAGES}
        if values and len(stages) == len(values):
            result["stage"] = {"path": wrap + stage, "values": stages}
        else:
            confirm.append(f"stage values at {stage}: " + (", ".join(v for v in values if v not in stages) or "undeclared"))
    result["confirm"] = confirm
    return result


def group_keys(group: dict, parent: str) -> list[str]:
    return [path[len(parent) + 1:] for path in group
            if path.startswith(parent + "/") and "/" not in path[len(parent) + 1:]]


def _feed(provider: str, name: str, mapping: dict, *, category: str, activity: str, server: str, tool: str,
          integration: str | None) -> dict:
    feed = {
        "provider": provider, "integration_id": integration or f"{provider}-{name}-v1", "server_name": server,
        "tool_name": tool, "category": category, "activity": activity, "rows": mapping["rows"],
        "shape": mapping["shape"], "id_paths": [mapping["id"]], "timestamp": mapping["timestamp"],
        "metrics": mapping["metrics"],
    }
    if stage := mapping.get("stage"):
        feed.update(stage_path=stage["path"], stages=stage["values"])
        # One payment reports several phases under one ID. Keep each phase as its own record.
        feed["id_paths"].append(stage["path"])
    return feed


def _finish(name: str, case: dict, mapping: dict, review: dict, build) -> dict:
    if not all(mapping.get(key) for key in ("id", "timestamp", "metrics")):
        return {"plan": None, "review": review}
    case = {**case, "feed": build(mapping)}
    MCPFeed(**case["feed"])
    return {"plan": {name: case}, "review": review}


def _labels(*values: str) -> None:
    if not all(isinstance(value, str) and _NAME.fullmatch(value) and not _SENSITIVE.search(value) for value in values):
        raise ValueError("use short labels with letters, digits, periods, underscores or hyphens")


def _operations(document: dict):
    paths = document.get("paths")
    if not isinstance(paths, dict) or not (str(document.get("openapi", "")).startswith("3.")
                                           or document.get("swagger") == "2.0"):
        raise ValueError("expected OpenAPI 3.x or Swagger 2.0")
    for path, item in islice(paths.items(), 5000):
        item = _resolve(document, item)
        operation = item.get("get")
        if isinstance(operation, dict) and isinstance(path, str) and path.startswith("/"):
            yield path, item, operation


def openapi_operations(document: dict) -> list[dict]:
    """List GET operations. Other methods can change an account and stay out."""
    return [{"operation": operation.get("operationId") or path, "path": path,
             "deprecated": operation.get("deprecated") is True} for path, _, operation in _operations(document)]


def _auth(document: dict, operation: dict) -> tuple[dict, list[str]]:
    schemes = (document.get("components") or {}).get("securitySchemes") or document.get("securityDefinitions") or {}
    requirement = operation.get("security", document.get("security")) or []
    case, notes = {}, []
    for name in (requirement[0] if requirement and isinstance(requirement[0], dict) else {}):
        scheme = _resolve(document, schemes.get(name, {}))
        kind, where = scheme.get("type"), scheme.get("in")
        if kind == "apiKey" and where == "header":
            header = str(scheme.get("name", ""))
            if header.lower() == "authorization":
                notes.append("set <PREFIX>_TOKEN if this header takes a bearer token")
            elif re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,63}", header) and header.lower() not in _RESERVED:
                case["api_key_header"] = header
                notes.append("set <PREFIX>_API_KEY")
        elif kind == "apiKey":
            notes.append(f"{where} API keys are unsupported because URLs and cookies can be logged")
        elif kind == "basic" or (kind == "http" and str(scheme.get("scheme")).lower() == "basic"):
            notes.append("set <PREFIX>_BASIC to username:password")
        elif kind == "oauth2" and "clientCredentials" in (scheme.get("flows") or {}):
            notes.append("set <PREFIX>_OAUTH_URL, <PREFIX>_CLIENT_ID and <PREFIX>_CLIENT_SECRET, "
                         "with read-only scopes in <PREFIX>_OAUTH_SCOPE")
        elif kind in {"http", "oauth2", "openIdConnect"}:
            notes.append("set <PREFIX>_TOKEN to a read-only bearer token")
        else:
            notes.append("signed or custom authorization needs a dedicated reader")
    return case, notes


def openapi_plan(document: dict, operation: str, *, provider: str, env: str, category: str = "other",
                 activity: str | None = None, integration: str | None = None, choices: dict | None = None) -> dict:
    """Return a draft REST plan and the questions a person must answer before using it."""
    matches = [item for item in _operations(document) if operation in (item[2].get("operationId"), item[0])]
    if len(matches) != 1:
        raise ValueError("choose one listed GET operation")
    path, item, spec = matches[0]
    label = _snake(spec.get("operationId") or path)[:48] or "read"
    activity = activity or label
    _labels(provider, activity)
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", env):
        raise ValueError("invalid environment prefix")
    responses = spec.get("responses") or {}
    success = next((responses[code] for code in ("200", 200, "2XX", "default") if code in responses), None)
    if success is None:
        raise ValueError("the operation declares no success response")
    success = _resolve(document, success)
    schema = success.get("schema")
    if schema is None:
        content = success.get("content") or {}
        media = next((value for key, value in content.items() if re.match(r"application/([\w.+-]+\+)?json", key)), None)
        schema = (media or {}).get("schema")
    if not schema:
        raise ValueError("the operation declares no JSON response schema")
    fields = schema_fields(document, schema)
    mapping = _chosen(fields, choices)
    confirm = list(mapping.pop("confirm"))
    parameters = {}
    for raw in [*(item.get("parameters") or []), *(spec.get("parameters") or [])]:
        parameter = _resolve(document, raw)
        if parameter.get("in") in {"query", "path", "header"} and isinstance(parameter.get("name"), str):
            parameters[parameter["in"], parameter["name"]] = parameter
    query = {name: p for (where, name), p in parameters.items() if where == "query"}
    snake = {_snake(name): name for name in query}
    case, notes = _auth(document, spec)
    confirm += notes
    case = {"reader": "rest", "env": env, "arguments": {}, **case}
    for (where, name), parameter in parameters.items():
        if where == "path":
            confirm.append(f"path value {name}: include it in {env}_URL")
        elif where == "header" and parameter.get("required"):
            confirm.append(f"required header {name}: unsupported")
    root = mapping.get("rows", "")
    cursors = {p: s for p, s in fields.items() if "/0" not in p and not (root and p.startswith(root + "/"))}
    cursor, argument = _one(cursors, _CURSORS, depth=3), next((snake[n] for n in _CURSOR_ARGS if n in snake), None)
    feed_extra = {}
    if cursor and argument:
        feed_extra = {"next_cursor": cursor, "cursor_arg": argument}
        confirm.append(f"cursor {cursor} fills {argument}")
    size = next((snake[n] for n in ("limit", "page_size", "per_page", "count") if n in snake), None)
    if size:
        declared = _resolve(document, query[size].get("schema") or query[size]).get("maximum")
        case["arguments"][size] = min(100, declared) if type(declared) is int and declared > 0 else 100
    if not feed_extra and size and (pager := next((snake[n] for n in ("page", "offset", "skip") if n in snake), None)):
        count = case["arguments"][size]
        case["page"] = {"arg": pager, "start": 1 if _snake(pager) == "page" else 0,
                        "step": 1 if _snake(pager) == "page" else count, "size": count}
        confirm.append(f"{pager} starts at {case['page']['start']}")
    pair = next(((snake[a], snake[b]) for a, b in _WINDOWS if a in snake and b in snake), None)
    if pair:
        case["window_args"] = list(pair)
        kinds = {_resolve(document, query[name].get("schema") or query[name]).get("type") for name in pair}
        if kinds == {"integer"}:
            case["window_format"] = "unix"
            confirm.append("window times: seconds or milliseconds")
    for name, parameter in query.items():
        if parameter.get("required") and name not in (*case["arguments"], *(pair or ()), feed_extra.get("cursor_arg")):
            confirm.append(f"required argument {name}")
    servers = document.get("servers") or []
    declared = servers[0].get("url") if servers and isinstance(servers[0], dict) else None
    if not declared and document.get("host"):
        declared = "https://" + str(document["host"]) + str(document.get("basePath", ""))
    review = {"operation": spec.get("operationId") or path, "method": "GET",
              "set": {f"{env}_URL": f"{str(declared or 'https://<host>').rstrip('/')}{path}"},
              "confirm": confirm, "fields": sorted(fields)[:200],
              **{k: mapping[k] for k in ("unit_candidates", "candidates") if k in mapping}}
    return _finish(label[:48], case, mapping, review, lambda m: {**_feed(
        provider, label, m, category=category, activity=activity, server="rest", tool=label, integration=integration),
        **feed_extra})


INTROSPECTION = """query AetherIntrospection { __schema { queryType { name } types { kind name
 enumValues { name } fields { name args { name type { ...T } } type { ...T } } } } }
fragment T on __Type { kind name ofType { kind name ofType { kind name ofType { kind name ofType { kind name } } } } }"""


def _unwrap(kind: dict) -> tuple[dict, bool, bool]:
    """Return the named type, whether it is a list, and whether it is required."""
    required, listed = kind.get("kind") == "NON_NULL", False
    for _ in range(8):
        if kind.get("kind") not in {"NON_NULL", "LIST"}:
            return kind, listed, required
        listed |= kind["kind"] == "LIST"
        kind = kind.get("ofType") or {}
    raise ValueError("unsupported nested type")


def _type_text(kind: dict) -> str:
    if kind["kind"] == "NON_NULL":
        return _type_text(kind["ofType"]) + "!"
    if kind["kind"] == "LIST":
        return "[" + _type_text(kind["ofType"]) + "]"
    return kind["name"]


def _graphql_types(introspection: dict) -> tuple[dict, dict]:
    schema = introspection.get("data", introspection)["__schema"]
    types = {t["name"]: t for t in schema["types"] if isinstance(t.get("name"), str)}
    return types, types[schema["queryType"]["name"]]


def graphql_operations(introspection: dict) -> list[dict]:
    """List root query fields. Mutations and subscriptions stay out."""
    _, root = _graphql_types(introspection)
    return [{"operation": field["name"], "arguments": [a["name"] for a in field["args"]]} for field in root["fields"]]


_SCALARS = {"Int": "integer", "Float": "number", "Boolean": "boolean"}
_GQL_NAME = re.compile(r"[_A-Za-z][_0-9A-Za-z]{0,63}")


def _selection(paths: list[str], base: str) -> str:
    tree: dict = {}
    for path in paths:
        node = tree
        for part in path[len(base) + 1:].split("/"):
            if part != "0":
                node = node.setdefault(part, {})

    def render(node: dict) -> str:
        return " ".join(name + (f" {{ {render(child)} }}" if child else "") for name, child in node.items())
    return render(tree)


def graphql_plan(introspection: dict, operation: str, *, provider: str, env: str, category: str = "other",
                 activity: str | None = None, integration: str | None = None, choices: dict | None = None) -> dict:
    """Generate one read-only query, its cursor and a draft mapping."""
    types, root = _graphql_types(introspection)
    field = next((f for f in root["fields"] if f["name"] == operation), None)
    if not field or not _GQL_NAME.fullmatch(operation):
        raise ValueError("choose one listed query field")
    label = _snake(operation)[:48]
    activity = activity or label
    _labels(provider, activity)
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", env):
        raise ValueError("invalid environment prefix")
    fields: dict[str, dict] = {}
    budget = 200

    def visit(name: str, path: str, depth: int, parents: frozenset) -> None:
        nonlocal budget
        for child in types[name].get("fields") or []:
            kind, listed, _ = _unwrap(child["type"])
            if (budget <= 0 or not _GQL_NAME.fullmatch(child["name"]) or _SENSITIVE.search(child["name"])
                    or any(_unwrap(a["type"])[2] for a in child["args"])):
                continue
            here = f"{path}/{child['name']}"
            wrapper = child["name"] in {"nodes", "edges", "node"}
            if kind["kind"] in {"SCALAR", "ENUM"}:
                if listed:
                    continue
                budget -= 1
                values = [v["name"] for v in types.get(kind["name"], {}).get("enumValues") or []]
                fields[here] = {"type": _SCALARS.get(kind["name"], "string"), "format": None, "enum": values}
            elif kind["kind"] == "OBJECT" and (depth or wrapper) and kind["name"] not in parents:
                # A connection's edges and nodes repeat the same records. Read nodes when both exist.
                if child["name"] == "edges" and any(f["name"] == "nodes" for f in types[name]["fields"]):
                    continue
                if listed and not wrapper:
                    continue
                # Follow a connection to its records, then only one level of related objects.
                visit(kind["name"], here + ("/0" if listed else ""), depth if wrapper else 0, parents | {kind["name"]})

    kind, listed, _ = _unwrap(field["type"])
    if kind["kind"] != "OBJECT":
        raise ValueError("choose a query that returns records")
    base = f"/data/{operation}"
    visit(kind["name"], base + ("/0" if listed else ""), 1, frozenset({kind["name"]}))
    if not fields:
        raise ValueError("the query exposes no readable fields")
    mapping = _chosen({p: s for p, s in fields.items() if "/pageInfo/" not in p}, choices)
    confirm = list(mapping.pop("confirm"))
    arguments, declared, used = {}, [], []
    case = {"reader": "graphql", "env": env}
    feed_extra = {}
    known = {a["name"]: a for a in field["args"] if _GQL_NAME.fullmatch(a["name"])}
    cursor = f"{base}/pageInfo/endCursor"
    size = next((n for n in ("first", "limit") if n in known), None)
    if size:
        arguments[size] = 100
        used.append(size)
    if "after" in known and cursor in fields:
        feed_extra = {"next_cursor": cursor, "cursor_arg": "after"}
        case["has_next"] = f"{base}/pageInfo/hasNextPage"
        used.append("after")
    elif size and (pager := next((n for n in ("skip", "offset") if n in known), None)):
        case["page"] = {"arg": pager, "start": 0, "step": 100, "size": 100}
        confirm.append("skip paging can miss records added during a read. Prefer a time filter")
        used.append(pager)
    for name, argument in known.items():
        if name not in used and _unwrap(argument["type"])[2]:
            used.append(name)
            confirm.append(f"required argument {name}: {_type_text(argument['type'])}")
    for name in used:
        declared.append(f"${name}: {_type_text(known[name]['type'])}")
    call = operation + (f"({', '.join(f'{n}: ${n}' for n in used)})" if used else "")
    head = "query AetherRead" + (f"({', '.join(declared)})" if declared else "")
    # Ask only for what the mapping uses. A schema often exposes personal fields beside amounts.
    prefix = mapping.get("rows", "") + ("/0" if mapping.get("shape") == "list" else "")
    wanted = [prefix + path for path in (mapping.get("id"), mapping.get("timestamp"), *mapping.get("metrics", {}).values(),
                                         *mapping.get("unit_candidates", {}).values()) if path]
    wanted += [path for path in fields if feed_extra and "/pageInfo/" in path
               and path.endswith(("/hasNextPage", "/endCursor"))]
    wanted += [path for path in fields if path.startswith(prefix + "/") and _snake(path.rsplit("/", 1)[1]) in
               ("status", "state", "stage") and path.count("/") == prefix.count("/") + 1]
    if not wanted:
        wanted = [path for path in fields if path.replace("/0", "").count("/") <= 3]
    selection = _selection(wanted, base)
    case.update(query=f"{head} {{ {call} {{ {selection} }} }}", arguments=arguments)
    confirm.append(f"filters: {', '.join(n for n in known if n not in used) or 'none declared'}")
    review = {"operation": operation, "method": "query", "set": {f"{env}_URL": "https://<host>/graphql"},
              "confirm": confirm, "fields": sorted(fields)[:200], "query": case["query"],
              **{k: mapping[k] for k in ("unit_candidates", "candidates") if k in mapping}}
    return _finish(label, case, mapping, review, lambda m: {**_feed(
        provider, label, m, category=category, activity=activity, server="graphql", tool=label, integration=integration),
        **feed_extra})

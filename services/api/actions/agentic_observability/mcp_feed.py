"""Bounded MCP reports. Feed attribution is independent of actor authority."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, model_validator

from ingestion.ingestion.validation import scrub_sensitive_fields
from shared.graph.graph import VertexType, get_graph_client

_Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$")]
_Dimension = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}$")]
_Metric = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
_Number = Annotated[str, Field(max_length=96, pattern=r"^-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?$")]


class FeedSubject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["agent", "human", "wallet", "organization"]
    id: str = Field(min_length=1, max_length=256)

    async def permits_link(self, tenant_id: str) -> bool:
        if self.kind != "human":
            return True
        from governance.consent.authority import evaluate_consent
        allowed, _ = await evaluate_consent(tenant_id, self.id, None, "financial_activity")
        return allowed

    async def exists_in(self, tenant_id: str) -> bool:
        vertex = await get_graph_client().get_vertex_for_tenant(tenant_id, self.id)
        return vertex is not None and vertex.vertex_type == {
            "agent": VertexType.AGENT, "human": VertexType.USER,
            "wallet": VertexType.WALLET, "organization": VertexType.ORGANIZATION,
        }[self.kind]


_Role = Literal["requester", "approver", "operator", "payer", "payee", "wallet", "principal"]
_Stage = Literal[
    "requested", "quoted", "approved", "denied", "submitted", "pending", "partially_filled",
    "filled", "confirmed", "settled", "failed", "expired", "cancelled", "reversed", "removed",
    "authorized", "captured", "voided", "refunded", "disputed", "dispute_won", "charged_back",
]


class MCPFeedObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(min_length=1, max_length=256)
    provider: _Name
    integration_id: _Name
    server_name: _Name
    tool_name: _Name
    record_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_at: AwareDatetime
    activity: _Name
    category: Literal["wallet", "payment", "x402", "perpetuals", "exchange", "blockchain", "defi", "market", "other"]
    dimensions: dict[Literal["network", "rail", "instrument", "currency"], _Dimension] = Field(default_factory=dict)
    metrics: dict[_Metric, _Number] = Field(max_length=24)
    # Shared only when sources point to the same external event in an agreed namespace.
    correlation_id: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    metric_units: dict[_Metric, _Dimension] = Field(default_factory=dict)
    basis: Literal["source_reported", "user_declared", "inferred"] = "source_reported"
    channel: Literal["mcp", "rest", "rpc", "webhook", "import", "sdk"] = "mcp"
    max_age_seconds: int | None = Field(None, ge=1, le=31536000, strict=True)
    stage: _Stage | None = None
    participants: dict[_Role, FeedSubject] = Field(default_factory=dict)
    prior_observation_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    # The same connector's earlier statement about this record, which this report corrects.
    supersedes_record_id: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    public_sample: StrictBool = False
    approximate: StrictBool = False
    subject: FeedSubject | None = None
    execution_by_aether: Literal[False] = False

    def roles(self) -> dict[str, FeedSubject]:
        roles = dict(self.participants)
        if self.subject:
            roles["subject"] = self.subject
        return roles

    def subjects(self) -> dict[str, FeedSubject]:
        return {s.id: s for s in self.roles().values()}

    def freshness(self, now: datetime) -> str:
        age = (now - self.observed_at).total_seconds()
        if age < -60:
            return "future"
        if not self.max_age_seconds:
            return "unknown"
        return "stale" if age > self.max_age_seconds else "within_window"

    @model_validator(mode="after")
    def validate_metrics(self) -> MCPFeedObservation:
        if self.metric_units.keys() - self.metrics.keys():
            raise ValueError("unit without a metric")
        if self.public_sample and self.correlation_id:
            raise ValueError("public context cannot identify an account event")
        if self.approximate and not self.public_sample:
            raise ValueError("approximate metrics require a public sample")
        if not self.metrics and not (self.stage and self.participants):
            raise ValueError("expected metrics or a participant event with a stage")
        if self.supersedes_record_id == self.record_id:
            raise ValueError("a record cannot correct itself")
        if len({(s.kind, s.id) for s in self.roles().values()}) != len(self.subjects()):
            raise ValueError("inconsistent subject kinds")
        if "wallet" in self.participants and self.participants["wallet"].kind != "wallet":
            raise ValueError("wallet role requires a wallet")
        if self.public_sample and (self.roles() or self.prior_observation_id):
            raise ValueError("public samples cannot carry subjects")
        if scrub_sensitive_fields(self.metrics)[1]:
            raise ValueError("restricted metric name")
        return self


def feed_rights_source(integration_id: str) -> str:
    """The data-rights source of a collector that runs at the tenant and sends its reports here."""
    return f"financial_feed:{integration_id}"


def account_rights_source(connection: str) -> str:
    """The data-rights source of an account that Aether reads itself."""
    return f"financial_account:{connection}"


def account_feed(connection: str, source: str) -> str:
    """The feed name of one source that Aether reads from a connected account."""
    return f"account-{connection[:16]}-{source}"


def financial_report(payload: Mapping[str, Any]) -> dict | None:
    """The report inside a stored event, or None when the event is no financial report.

    Only ``source``, which the server sets, makes an event one. The properties of an SDK event are its
    sender's own, so a report found there is a claim and decides nothing.
    """
    properties = payload.get("properties")
    feed = properties.get("mcpFeed") if isinstance(properties, dict) else None
    return feed if payload.get("source") == "agentic_observability" and isinstance(feed, dict) else None


def stored_rights_source(payload: dict, connections: Iterable[str] = ()) -> str | None:
    """Which source governs a stored financial report, or None when the event is no such report.

    ``connections`` are the tenant's accounts, disconnected ones included (``known_accounts``). A report from before the
    stamp names its account only through its feed, so without them it would look
    like a collector of the tenant's own.
    """
    feed = financial_report(payload)
    if feed is None:
        return None
    stamp = payload["properties"].get("sourceRights")
    named = stamp.get("source_id") if isinstance(stamp, dict) else None
    if named:
        return str(named)
    name = str(feed.get("integration_id") or "")
    account = next((item for item in connections if name.startswith(account_feed(item, ""))), None)
    return account_rights_source(account) if account else feed_rights_source(name)


def payload_intact(row: dict) -> bool:
    """Verify the persisted receipt content only. A matching digest grants no source authority."""
    from ingestion.ingestion.bronze_bulk import _payload_bytes_and_hash

    payload = row.get("payload")
    return isinstance(payload, dict) and row.get("payload_hash") == _payload_bytes_and_hash(payload)[1]


async def read_report(tenant_id: str, event_id: str) -> tuple[MCPFeedObservation, str] | None:
    """Exact tenant-scoped receipt lookup. Never return the raw Bronze row."""
    from ingestion.ingestion.bronze_bulk import _bronze_id
    from ingestion.ingestion.validation import SCHEMA_VERSION
    from repositories.lake import BronzeRepository

    row = await BronzeRepository("sdk_events").find_by_id(_bronze_id(tenant_id, event_id, SCHEMA_VERSION))
    if (not row or row.get("tenant_id") != tenant_id or row.get("event_id") != event_id
            or row.get("source") != "agentic_observability" or row.get("source_tag") != "mcp"):
        return None
    if not payload_intact(row):
        return None
    data = row["payload"]["properties"].get("mcpFeed")
    if not data:
        return None
    report = MCPFeedObservation.model_validate(data)
    if report.tenant_id != tenant_id:
        return None
    for subject in report.subjects().values():
        if not await subject.exists_in(tenant_id) or not await subject.permits_link(tenant_id):
            return None
    return report, row["received_at"]


async def corrected_reports(tenant_id: str, report: MCPFeedObservation, event_id: str) -> set[str]:
    """Receipts about the same record that its connector later replaced, this one included if it was."""
    from actions.agentic_observability.financial_analytics import superseded
    from repositories.lake import BronzeRepository

    records = [item for item in (report.record_id, report.supersedes_record_id) if item]
    rows = await BronzeRepository("sdk_events").find_feed_page(tenant_id, corrects=records, limit=100)
    known = [(row["event_id"], MCPFeedObservation.model_validate(row["payload"]["properties"]["mcpFeed"]),
              row["received_at"]) for row in rows if payload_intact(row)]
    if event_id not in {item[0] for item in known}:
        # It corrects nothing, so every correction of it came later.
        known.append((event_id, report, "0001-01-01T00:00:00+00:00"))
    return superseded(known)


def evidence_summary(report: MCPFeedObservation, received_at: str) -> dict:
    """Only expose the mapped attributes of this one source report."""
    return {
        "receipt_integrity": "verified", "basis": report.basis, "metric_units": report.metric_units,
        **({"public_sample": True, "source": {"server": report.server_name, "tool": report.tool_name,
                                              "integration": report.integration_id}} if report.public_sample else {}),
        "provider": report.provider, "activity": report.activity, "channel": report.channel,
        "stage": report.stage, "observed_at": report.observed_at.isoformat(), "received_at": received_at,
        "freshness": report.freshness(datetime.now(timezone.utc)), "max_age_seconds": report.max_age_seconds,
        "participants": [{"role": role, "kind": s.kind, "id": s.id} for role, s in report.roles().items()],
        "dimensions": report.dimensions, "metrics": report.metrics, "approximate": report.approximate,
        "is_correction": report.supersedes_record_id is not None,
    }


async def delegation_context(report: MCPFeedObservation) -> list[dict[str, str]]:
    """Compare co-reported humans and agents with existing time-bounded graph evidence.

    Never infer a grant from co-occurrence. Even a matching edge says nothing
    about whether this particular action was within the delegated scope.
    """
    from governance.consent.authority import evaluate_consent
    from shared.graph.graph import EdgeType

    people = [s.id for s in report.subjects().values() if s.kind == "human"]
    agents = [s.id for s in report.subjects().values() if s.kind == "agent"]
    result = []
    if not agents:
        return result
    for person in people:
        allowed, _ = await evaluate_consent(report.tenant_id, person, None, "agent")
        matches = set()
        if allowed:
            for edge in await get_graph_client().get_edges(person, edge_type=EdgeType.DELEGATES):
                props = edge.properties
                if (props.get("tenant_id") != report.tenant_id or props.get("consent_purpose") != "agent"
                        or props.get("revoked_at") or props.get("superseded_at")
                        or edge.from_vertex_id != person or edge.to_vertex_id not in agents):
                    continue
                try:
                    start = datetime.fromisoformat(props["valid_from"])
                    end = datetime.fromisoformat(props["valid_to"]) if props.get("valid_to") else None
                    if start <= report.observed_at and (end is None or report.observed_at < end):
                        matches.add(edge.to_vertex_id)
                except (KeyError, TypeError, ValueError):
                    continue
        for agent in agents:
            result.append({
                "human": person, "agent": agent,
                "status": "recorded" if agent in matches else ("no_dated_match" if allowed else "unavailable"),
            })
    return result

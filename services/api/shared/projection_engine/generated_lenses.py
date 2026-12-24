# DO NOT EDIT — generated from packages/shared/contracts/lens-registry.json
# Run: python scripts/generate_platform_contracts.py
"""Generated projection-engine lens registry (A8 projection engine)."""

from __future__ import annotations

LENS_REGISTRY_CONTRACT_VERSION = "1.0.0"

# Lens kinds a lens may be.
LENS_KINDS: tuple[str, ...] = ("base", "overlay")

# Registered projection-engine lenses (sorted).
LENS_IDS: tuple[str, ...] = (
    "agent",
    "agent_leaderboard",
    "agent_weather",
    "attribution",
    "campaign",
    "communication",
    "consent",
    "data_quality",
    "deployment",
    "economic",
    "engagementfi",
    "episode",
    "evidence",
    "execution",
    "flight_recorder",
    "fraud",
    "geographic",
    "ghost_market",
    "infrastructure",
    "journey",
    "narrative",
    "operational",
    "outcome",
    "parallel_worlds",
    "payment",
    "policy",
    "population",
    "propagation",
    "relationship",
    "rewind",
    "risk",
    "security",
    "socialfi",
    "source",
    "standard",
    "temporal",
    "trust",
    "wallet",
)

# Full lens definitions (sorted by lens id).
LENS_DEFINITIONS: dict[str, dict] = {
    "agent": {
        "id": "agent",
        "displayName": "Agent",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through agentic structure — agents, access, tool use, executions. Composes with the agent360 / execution360 projections.",
        "domain": "agentic",
        "applicableSubjectKinds": ("agent", "entity"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "agent_leaderboard": {
        "id": "agent_leaderboard",
        "displayName": "Agent Leaderboard",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views a workspace's own tracked agents by the share of accepted work that was not reopened, rejected, reversed or refunded within seven days, adjusted for the kind of task, with its range and sample sizes. Below twenty comparable pieces an agent is not ranked, and overlapping ranges share a rank. Beside it stands what each kind of work returned to people. Reads through /v1/choice360/leaderboard; writes nothing, is reported and not verified, and never ranks or times a person.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent",),
        "temporalModes": ("window",),
        "default": False
    },
    "agent_weather": {
        "id": "agent_weather",
        "displayName": "Agent Weather",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views agent tasks by what they shared: the first recorded use of a provider version, a model or a rule version, the tasks exposed to it and how each ended, beside the tasks at the same time that were not exposed and the number for which that is unknown, and which agents depend on what now. Reads the workspace's own tracked agents through /v1/choice360/weather; writes nothing, is reported and not verified, never says that a change caused an end, and does not predict.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent",),
        "temporalModes": ("window",),
        "default": False
    },
    "attribution": {
        "id": "attribution",
        "displayName": "Attribution",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views conversions through attribution — credits, models, touchpoint contributions. Composes with the outcome360 measurement engine.",
        "domain": "attribution",
        "applicableSubjectKinds": ("campaign", "episode"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "campaign": {
        "id": "campaign",
        "displayName": "Campaign",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds campaign structure — campaign facts, touchpoints, quality, source mapping. Composes with the campaign360 projection.",
        "domain": "campaign",
        "applicableSubjectKinds": ("campaign", "episode", "population", "source"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "communication": {
        "id": "communication",
        "displayName": "Communication",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through outbound communication — channels, messages, delivery, engagement. Composes with the communication360 projection.",
        "domain": "communication",
        "applicableSubjectKinds": ("campaign", "episode", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "consent": {
        "id": "consent",
        "displayName": "Consent",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through consent — consent state, historical consent evaluation, permitted purposes. Composes with policy evaluation; never leaks a use outside consented purposes.",
        "domain": "consent",
        "applicableSubjectKinds": ("entity", "population"),
        "temporalModes": ("as_of", "compare", "window"),
        "default": False
    },
    "data_quality": {
        "id": "data_quality",
        "displayName": "Data Quality",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through data quality — completeness, freshness, confidence, limitations. A data-quality section always accompanies the sections it qualifies.",
        "domain": "data_quality",
        "applicableSubjectKinds": ("campaign", "cluster", "connection", "entity", "population", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "deployment": {
        "id": "deployment",
        "displayName": "Deployment",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds deployment structure — deployments, rollouts, environments, target states. Composes with the infrastructure360 projection.",
        "domain": "deployment",
        "applicableSubjectKinds": ("deployment", "entity", "infrastructure"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "economic": {
        "id": "economic",
        "displayName": "Economic",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through economic value — flows, positions, obligations, allocations, settlements, cost/margin/exposure. Composes with the economic360 projection; never sums mixed currencies.",
        "domain": "economic",
        "applicableSubjectKinds": ("campaign", "entity", "episode", "population", "source"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "engagementfi": {
        "id": "engagementfi",
        "displayName": "EngagementFi",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds engagement mechanics — social interactions, content and communities, and the relationship and incentive structure that drives or discounts that engagement. Surfaces the M1 filter-field categories social, relationship, incentive, source and evidence over the social360 projection, gated so correlated observations are never counted as independent evidence.",
        "domain": "engagementfi",
        "applicableSubjectKinds": ("agent", "campaign", "entity", "population", "relationship", "source"),
        "temporalModes": ("relative", "window"),
        "default": False
    },
    "episode": {
        "id": "episode",
        "displayName": "Episode",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject as a sequence of episodes — events, boundaries, continuity, arc structure.",
        "domain": "episode",
        "applicableSubjectKinds": ("campaign", "entity", "episode"),
        "temporalModes": ("relative", "window"),
        "default": False
    },
    "evidence": {
        "id": "evidence",
        "displayName": "Evidence",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds evidence — evidence refs, provenance, grounding of every claim. Every claim rendered under this lens must carry evidence refs or be marked ungrounded.",
        "domain": "evidence",
        "applicableSubjectKinds": ("campaign", "cluster", "connection", "entity", "episode", "relationship", "source"),
        "temporalModes": ("as_of", "compare", "window"),
        "default": False
    },
    "execution": {
        "id": "execution",
        "displayName": "Execution",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds execution — actions taken, jobs, flows, resources consumed, outcomes produced. Composes with the execution360 projection.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent", "entity", "episode"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "flight_recorder": {
        "id": "flight_recorder",
        "displayName": "Flight Recorder",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views an agent run as an ordered record: each step at its time in its own agent's lane, how each call ended, each point where the agent failed, was refused, switched or gave up, and every part that was not recorded as a named gap. Reads the caller's own imported agent sessions through /v1/agent-sessions; writes nothing, is reported and not verified, and marks what only the agent said as claimed.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent", "episode"),
        "temporalModes": ("as_of", "window"),
        "default": False
    },
    "fraud": {
        "id": "fraud",
        "displayName": "Fraud",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds fraudulent structure — fraud synthesis, graph motifs, anomaly concentration. Composes with the fraud360 projection.",
        "domain": "fraud",
        "applicableSubjectKinds": ("agent", "entity", "relationship"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "geographic": {
        "id": "geographic",
        "displayName": "Geographic",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views a subject through place — locations, regions, geo observations, movement. Composes with the geographic360 projection's context-capsule semantics.",
        "domain": "spatial",
        "applicableSubjectKinds": ("entity", "population", "source"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "ghost_market": {
        "id": "ghost_market",
        "displayName": "Ghost Market",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views agent decisions by what was not used: each option an agent could see and dropped, as passed over, blocked by a rule, or tried, beside the option it used and with the recorded reason or unknown, and each task that nothing on record completed. Reads the workspace's own tracked agents through /v1/choice360/ghosts; writes nothing, is reported and not verified, and cannot show what another workspace's agents dropped.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent",),
        "temporalModes": ("window",),
        "default": False
    },
    "infrastructure": {
        "id": "infrastructure",
        "displayName": "Infrastructure",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through infrastructure — entities, deployments, state, relationships among infrastructure facts. Composes with the infrastructure360 projection (read-only).",
        "domain": "infrastructure",
        "applicableSubjectKinds": ("deployment", "entity", "infrastructure"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "journey": {
        "id": "journey",
        "displayName": "Journey",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds journey structure — touchpoints, stages, path, completion. Composes with the episode360 / outcome360 journey semantics.",
        "domain": "journey",
        "applicableSubjectKinds": ("campaign", "entity", "episode"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "narrative": {
        "id": "narrative",
        "displayName": "Narrative",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views a subject through narrative structure — narrative refs, the relationship arcs and evidence that ground them, and the fidelity-aware paths over which narrative propagates. Surfaces the M1 filter-field categories narrative, evidence, source, path, social and relationship over the social360 projection; every rendered claim resolves to evidence or is marked ungrounded.",
        "domain": "narrative",
        "applicableSubjectKinds": ("agent", "entity", "episode", "population", "relationship", "source"),
        "temporalModes": ("relative", "window"),
        "default": False
    },
    "operational": {
        "id": "operational",
        "displayName": "Operational",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through operations — operational health, coverage, workbench state. Composes with the operational_workbench projections.",
        "domain": "operational",
        "applicableSubjectKinds": ("cluster", "connection", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "outcome": {
        "id": "outcome",
        "displayName": "Outcome",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through outcomes — state, finality, transitions, chains, journey completion. Composes with the outcome360 projection.",
        "domain": "outcome",
        "applicableSubjectKinds": ("campaign", "entity", "episode", "population"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "parallel_worlds": {
        "id": "parallel_worlds",
        "displayName": "Parallel Worlds",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views past agent decisions as they would have stood had one recorded rule differed: a rule removed, a permission or a spending limit changed, or an option taken away. Each is replayed on its own up to the fork, with the options that would have been open, and those that cannot be replayed are counted. Reads the workspace's own tracked agents through /v1/choice360/worlds; changes no real rule, is a counterfactual estimate, and never names a likely pick or a result.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent",),
        "temporalModes": ("window",),
        "default": False
    },
    "payment": {
        "id": "payment",
        "displayName": "Payment",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds payment structure — payments, settlements, refunds, obligations. Composes with the economic360 payment authorities.",
        "domain": "payment",
        "applicableSubjectKinds": ("entity", "source"),
        "temporalModes": ("compare", "relative", "window"),
        "default": False
    },
    "policy": {
        "id": "policy",
        "displayName": "Policy",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through policy — governance constraints, export class, distillation risk, entitlements. A policy-supressed lens set drops the affected sections rather than rendering them.",
        "domain": "policy",
        "applicableSubjectKinds": ("campaign", "entity", "population", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "population": {
        "id": "population",
        "displayName": "Population",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views a subject as a member of a population or cohort — definitions, membership, clustering, comparison baselines.",
        "domain": "population",
        "applicableSubjectKinds": ("cluster", "entity", "population"),
        "temporalModes": ("relative", "window"),
        "default": False
    },
    "propagation": {
        "id": "propagation",
        "displayName": "Propagation & Diffusion",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views a subject through how a behavior moved through one tenant's own linked subjects: first-entry adoptions grouped by instrument and side, evidence-backed exposure paths over registered relationship predicates and in-app exposure events, separate reach, radius, breadth, velocity and lag metrics, an exposed-vs-unexposed baseline, and coordination signals. Computed server-side over the relationship360 and social360 projections; classifications are inferred claims, never causal, and unknown metrics stay unknown.",
        "domain": "propagation",
        "applicableSubjectKinds": ("entity", "episode", "population", "relationship"),
        "temporalModes": ("relative", "window"),
        "default": False
    },
    "relationship": {
        "id": "relationship",
        "displayName": "Relationship",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds the relationship graph — connections, edges, hop structure, graph motifs. Composes with the relationship360 projection.",
        "domain": "relationship",
        "applicableSubjectKinds": ("entity", "relationship"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "rewind": {
        "id": "rewind",
        "displayName": "Rewind",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views one piece of agent work that failed or was taken back, fork by fork from its end, and marks the earliest decision at which an option was open that the agent did not use; echoes are other decisions with the same options, refusals and path. Reads the workspace's own tracked agents through /v1/choice360/rewind and /v1/choice360/echoes; writes nothing, and never says that another option would have worked.",
        "domain": "execution",
        "applicableSubjectKinds": ("agent",),
        "temporalModes": ("window",),
        "default": False
    },
    "risk": {
        "id": "risk",
        "displayName": "Risk",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through risk — risk outputs, model governance, capability risk, exposure. Composes with the risk360 projection.",
        "domain": "risk",
        "applicableSubjectKinds": ("cluster", "entity", "population", "relationship"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "security": {
        "id": "security",
        "displayName": "Security",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through security posture — security state, exposure, hardening status. Composes with the infrastructure360 security authorities.",
        "domain": "security",
        "applicableSubjectKinds": ("deployment", "entity", "infrastructure"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "socialfi": {
        "id": "socialfi",
        "displayName": "SocialFi",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views a subject through its social-financial structure — cross-provider social identity, account and connection types, communities, interactions, and the incentive context that exposure creates. Surfaces the M1 filter-field categories social, relationship, incentive, source and evidence over the social360 projection. Absent incentive evidence is never rendered as organic and an unavailable social metric is never rendered as zero (unknown is a state, zero is a measurement).",
        "domain": "socialfi",
        "applicableSubjectKinds": ("agent", "connection", "entity", "population", "relationship", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "source": {
        "id": "source",
        "displayName": "Source",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through its sources — provider registry, source provenance, ingestion health, schema, coverage. Composes with the source360 projection.",
        "domain": "source",
        "applicableSubjectKinds": ("connection", "source"),
        "temporalModes": ("relative", "window"),
        "default": False
    },
    "standard": {
        "id": "standard",
        "displayName": "Standard",
        "kind": "base",
        "baseLens": None,
        "description": "The default lens: the plain, unadorned projection over canonical Aether truth — identity, relationship facts, graph, evidence, temporal, measurement. The identity element of lens composition; composing any overlay onto Standard leaves Standard intact.",
        "domain": "general",
        "applicableSubjectKinds": ("agent", "campaign", "cluster", "connection", "entity", "episode", "population", "relationship", "source"),
        "temporalModes": ("as_of", "compare", "relative", "window"),
        "default": True
    },
    "temporal": {
        "id": "temporal",
        "displayName": "Temporal",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Foregrounds temporal structure — state over time, transitions, validity, bitemporal history, correction deltas. When composed with COMPARE/CORRECTION_DIFF modes it is the dominant lens for change detection.",
        "domain": "temporal",
        "applicableSubjectKinds": ("campaign", "entity", "episode", "relationship", "source"),
        "temporalModes": ("as_of", "compare", "relative", "window"),
        "default": False
    },
    "trust": {
        "id": "trust",
        "displayName": "Trust",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through trust — reputation signals, provenance of the underlying truth, confidence of sources.",
        "domain": "trust",
        "applicableSubjectKinds": ("entity", "relationship", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
    "wallet": {
        "id": "wallet",
        "displayName": "Wallet",
        "kind": "overlay",
        "baseLens": "standard",
        "description": "Views the subject through wallet structure — wallet identities, balances, on-chain positions. Composes with the economic360 wallet/payment authorities.",
        "domain": "wallet",
        "applicableSubjectKinds": ("entity", "source"),
        "temporalModes": ("as_of", "relative", "window"),
        "default": False
    },
}

__all__ = [
    "LENS_DEFINITIONS",
    "LENS_IDS",
    "LENS_KINDS",
    "LENS_REGISTRY_CONTRACT_VERSION",
]

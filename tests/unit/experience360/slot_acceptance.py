"""Slot acceptance ledger (WO-08): which seeded scenario proves each required slot.

A required 360 slot is accepted only when a seeded, public-route scenario reads
it ``available`` with evidence. ``PROOFS`` maps each journey to the slots it
proves (frame key = surface, or ``surface:<subject>`` for journeys that read
several subjects); every journey test asserts its own entries through
:func:`assert_proofs`, so a proof that stops holding fails CI.

* A proven slot must not keep a ``partialImplementationReason`` (a remaining
  build gap). Its ``disclosedLimitations`` stay: they are shown on every read
  and bound what the evidence claims, without blocking ``available``.
* Every required slot with no partial reason must be proven here, or be listed
  in ``AWAITING_PROOF`` (unmarked in the registry but not yet shown available
  by any scenario). That list may only shrink.
"""
from __future__ import annotations

from typing import Any

#: journey -> surface -> slots the journey proves ``available``.
PROOFS: dict[str, dict[str, tuple[str, ...]]] = {
    "choice": {
        # replaced and fulfilled stay partial: no source records either.
        "choice360": ("request", "available", "permitted", "recommended", "selected", "attempted",
                      "evidence_trace"),
    },
    "agentic": {
        "agent360": ("execution_history", "tool_usage"),
        "execution360": ("actor_attribution", "inputs_outputs", "plan_steps"),
    },
    "agent_identity": {
        # policy_boundary: complete exact reads of the stored grant and both
        # runs' recorded decisions (one allowed, one denied against that grant).
        # risk_summary: the denied request is observed agentic risk on the agent.
        "agent360": ("authority_envelope", "execution_history", "identity", "policy_boundary",
                     "risk_summary", "tool_usage"),
        # evidence_trace: the run's AI invocation facts and its canonical
        # AgentExecution, each read completely and linked by exact run id.
        # failures: those same complete run-linked reads list every observed
        # invocation and execution failure (external engines stay disclosed).
        # risk: a second step requests an undelegated refund; AETHER's denied
        # delegation check is observed risk assessed on that execution.
        # approvals: the tenant's server reports the person's approval of the
        # search step (approval_resolved); Aether observes it, never approves,
        # and never reads an execution outcome as an approval.
        "workflow360": ("actions", "actors", "agent_steps", "approvals", "evidence_trace", "failures",
                        "risk", "runs", "triggers", "workflow_summary"),
        # authority_check: the run's start names its requested action, and
        # AETHER records its own delegation-engine decision for the bound Agent.
        # approval_chain: the same reported approval decision, joined to the
        # exact run that names it (observed, never an x402 authorization).
        "execution360": ("approval_chain", "authority_check"),
        # agent_handoffs: the agent's reported search opened its episode and
        # is the trigger the denied step names; the episode links that
        # execution and the grant it ran under, by that exact event.
        # risk_flags: the denied delegation check is a current RiskSignal on
        # the agent, the episode's typed subject.
        "episode360": ("agent_handoffs", "risk_flags"),
    },
    "agentic_slots": {
        "episode360": ("episode_summary", "evidence_trace", "timeline"),
        "execution360": ("failures",),
        # memories / cards: the tenant's explicit memory about the agent (from
        # its two classified searches) and a card over it, each citing the
        # consent decision AETHER recorded at write time.
        # policy_state: that write-time decision plus the agent subject's
        # current consent for the purpose it was written under.
        # embeddings_meta: the tenant's embedding producer reports the vector
        # it wrote for that card, joined to the card and its write-time
        # consent decision (vector existence is a disclosed limitation).
        "memory360": ("cards", "conflicts", "decay", "embeddings_meta", "evidence_trace",
                      "memories", "policy_state", "semantic_summary", "source_links", "topics"),
        # policy_flags: the tenant reports agent risk over the observability
        # route; it is read back as an exact current reported observation.
        # agent_amplification: the agent moves funds under its delegation to
        # five distinct recipients; the derived fan-out signal cites the grant
        # and every transfer.
        "risk360": ("agent_amplification", "policy_flags"),
    },
    # Proved by the whole-catalog read (``test_seeded_catalog_run.py``): every
    # surface read over the public frames route for the seeded journeys' subjects.
    "catalog": {
        "agent360": ("capabilities", "delegation_chain", "evidence_trace", "owner_delegator"),
        "campaign360": ("signal_sources", "source_classification"),
        "commerce360": ("cart_checkout", "catalog_links", "exposures", "product_offer_summary"),
        "communications360": ("thread_summary",),
        "execution360": ("approval_chain", "evidence_trace", "execution_summary", "latency_cost",
                         "risk_events", "tool_calls"),
        "journey360": ("agent_interventions", "journey_summary"),
        # value_summary: the commerce buyer's reconciled order read from the
        # durable outcome-truth store through its bounded subject index.
        "profile360": ("agent_delegations", "location_temporal", "value_summary"),
        # quality: the onboarding web page view's gateway validation joined to
        # its install heartbeat; risk_flags: the onboarding Android event's
        # forged device attestation, assessed on that exact event.
        "signals360": ("quality", "risk_flags"),
    },
    "campaign": {
        # conversions: the canonical conversion joined to the campaign through
        # the touchpoints its SDK user ids made (verified identity crosswalk).
        # anomalies: the provider reached the cluster the tenant excluded, so
        # the targeting observation derived an exclusion-leakage finding; the
        # exact targeting and campaign Risk360 reads both completed.
        # cohorts_syndicates: the buyer cluster linked as the campaign audience,
        # its definition revision and the consented buyer's MEMBER_OF ledger
        # membership all resolved for the exact tenant.
        # performance: the importer attests the campaign's November spend
        # complete across platforms, the active Markov credits carry their run
        # completion on exact conversions, so attributed revenue and complete
        # spend in one currency give the campaign's ROAS.
        "campaign360": ("anomalies", "attribution", "campaign_identity", "cohorts_syndicates",
                        "conversions", "evidence_trace", "performance"),
        # campaigns: the newsletter landing's network place, recorded keyed by
        # the landing event, joins that event's canonical campaign touchpoint.
        # journeys: the buyer's SDK-user journey (read through the entity's
        # resolved SDK user ids) records the landing event among its event ids.
        # risk: the landing's network lookup (a hosted VPN, a datacenter network)
        # is the person's geographic RiskSignal and assessment citing that event.
        # timezone: the device's reported IANA zone on the landing event is a
        # source assertion for the exact place that event recorded.
        # normalization: the egress fact records its normalizer version, the
        # authority's validation version, the raw SDK event ref and timestamp.
        # activity_density: the recorded place counts in its Gold UTC
        # weekday/hour bin, naming the exact location fact.
        "location360": ("activity_density", "campaigns", "journeys", "normalization", "risk", "timezone"),
        # poisoning_evidence: a forged link claims a canonical campaign id the
        # tenant does not own; resolution rejects it and the claim is
        # campaign-spoofing detector evidence on the person.
        "risk360": ("poisoning_evidence",),
        "signals360": ("campaign_links",),
        "value360": ("attribution_credits", "confidence", "conversion_inventory"),
    },
    "comms": {
        "campaign360": ("evidence_trace", "touchpoints"),
        # profile_links: the recipient's resolved canonical profile, carried from
        # the Silver fact onto its canonical thread observation.
        # policy_state: the consent authority's current decision for the
        # recipient and the message's purpose, bound by the verified provider
        # identity the comms webhook resolved (carried into Silver by the
        # server-only connector-ingress marker).
        # participants / journey_links: the provider's signed participant
        # roster (tenant webhook secret from the credential authority) binds
        # the recipient by verified provider identity and names the canonical
        # conversation and the recipient's current journey.
        # response_events: the recipient's inbound reply, In-Reply-To the
        # campaign email, observed as a provider-reported reply association.
        # risk_flags: a later campaign email to the bound address hard-bounced,
        # observed communication risk on the recipient read under the
        # person's current analytics consent.
        # agent_authorship: the roster binds the tenant's sending agent as the
        # thread's author on the recipient's behalf; the recipient's
        # delegation (communication.author on that thread) resolves by its
        # provider reference and is allowed at the binding's event time.
        "communications360": (
            "agent_authorship", "campaign_links", "evidence_trace", "journey_links",
            "message_inventory", "participants", "policy_state", "profile_links",
            "response_events", "risk_flags",
        ),
        # communications: that roster's explicit journey and session-episode
        # context (the episode the recipient's own web session formed).
        # recommended_actions: the operator records a non-executable follow-up
        # intent on the journey's current version, citing one of its steps
        # (POST /v1/journeys/{id}/action-intents).
        "journey360": ("communications", "recommended_actions"),
        "episode360": ("communications",),
        # anomaly_events: the tenant's alerting records a Gold anomaly_alert
        # on the recipient citing the persisted hard-bounce RiskSignal; the
        # lake route verifies its single event reference before writing it.
        "risk360": ("anomaly_events",),
        # communications: the recipient's consent-bound campaign messages,
        # joined by verified provider identity; the recipient-only spine is a
        # disclosed limitation.
        "profile360": ("communications",),
        # communications: the recipient is the only member of a customer
        # organization (a human MEMBER_OF edge in the mutation ledger); the
        # complete roster's member Profile360 messages are each read under
        # that member's policy and consent.
        "account360": ("communications",),
    },
    "commerce_slots": {
        # journeys / profiles: the buyer is the organization's owner, a human
        # MEMBER_OF edge in the mutation ledger; the complete roster's member
        # Profile 360 frames and current journeys are each read under policy.
        # risk: the owner's evidenced Risk360 assessment is the organization's
        # member risk; the unassessed agent member stays disclosed.
        # contracts: the organization's Stripe subscription, tagged by the
        # tenant with the exact account id, arrives as a signed webhook.
        # value: the buyer member's own policy-checked Value360 value summary,
        # summed in USD across the complete member roster.
        "account360": ("account_summary", "agents", "contracts", "journeys", "members",
                       "profiles", "relationships", "risk", "value"),
        "campaign360": ("evidence_trace", "journeys"),
        "commerce360": ("campaign_links", "evidence_trace", "purchase", "value"),
        # Stripe payment rails: a signed card PaymentIntent and a crypto onramp
        # session for the Shopify order, by its exact commerce order reference.
        # Tenant-side computed commerce value for the person (gross, refunds, net).
        # ltv: the buyer's paid Shopify order becomes a canonical purchase
        # conversion (commerce_conversion_producer), read complete and exact.
        # revenue_events: the shop's reported partial refund names the same
        # order, so it is a revenue adjustment on that exact canonical purchase.
        # financial_risk: the reported chargeback on that purchase is observed
        # payment risk on the buyer, scored as the disputed share and assessed.
        # reconciliation: the second buyer's purchase conversion matches the
        # commerce ledger by exact order and payment IDs, amount and currency
        # (value360:buyer2). The first buyer pays twice (card + onramp), so
        # that order is never reconciled.
        "value360": ("evidence_trace", "financial_risk", "ltv", "reconciliation", "revenue_events",
                     "value_summary", "web2_value", "web3_value"),
        # The buyer's session episode: the paid order's own SDK event is an
        # event the episode recorded, so the purchase outcome and its active
        # attribution credits link to that exact episode.
        "episode360": ("attribution_links", "conversion_events"),
        # The buyer's SDK-user journey records the canonical person's purchase
        # (the conversion's evidence names this journey's own activity), and the
        # attribution run is linked to that exact current journey version.
        "journey360": ("attribution", "conversions"),
        # outcomes: the tenant's shopping agent runtime reports the model call
        # its workflow run made, naming the paid order's canonical purchase
        # outcome (read back over the public Value360 frame) by exact id.
        "workflow360": ("outcomes",),
    },
    "cross_device": {
        "agent360": ("execution_history", "spawned_agents", "tool_usage"),
        "execution360": ("actor_attribution", "plan_steps"),
        "profile360": ("evidence_trace",),
    },
    "people_slots": {
        # wallets: the tenant's canonical wallet link for the person, read
        # completely (current control and ownership stay unknown).
        "identity360": ("conflicts", "wallets"),
        # profiles: the location's subject is the exact canonical person; the
        # scope (identity, not place membership) is disclosed.
        "location360": ("evidence_trace", "geo_hierarchy", "place_summary", "profiles"),
        "profile360": ("identity_spine", "known_unknown_resolution", "relationships"),
    },
    "profile": {
        # The person's session episode, linked to the touchpoints and journey
        # its own events produced (reference linker + per-version link scan).
        "episode360": ("episode_summary", "evidence_trace", "participants", "sessions", "timeline", "touchpoints"),
        "identity360": ("aliases", "confidence", "devices_sessions", "evidence_trace", "identifier_inventory",
                        "match_evidence", "namespace_map", "policy_redactions"),
        # session_history: the person's resolved SDK session joins its exact
        # canonical session rollup and events; roster and timeline
        # completeness stay disclosed limits.
        # syndicates: the tenant opts a cohort into Syndicates and adds the
        # person through the governed, consent-checked membership path; the
        # live MEMBER_OF ledger edge proves it (roster completeness disclosed).
        "profile360": ("evidence_trace", "journey_participation", "risk_summary", "session_history",
                       "syndicates"),
        # syndicates: Social360 reads the same verified cohort membership.
        "social360": ("syndicates",),
        # value: a later purchase arrives from a second city; its own SDK
        # event is that place's source observation, so the canonical
        # conversion it produced is value recorded there.
        "location360": ("value",),
        # The site's explicit journey_abandoned event becomes a journey step
        # (journey lifecycle projector) and the compiler records it as the
        # current version's dropoff fact. stages: the tenant declares browse,
        # purchase and retention; the journey's page views and purchase enter
        # the first two and retention is not reached on the complete inventory.
        "journey360": ("dropoffs", "episodes", "evidence_trace", "stages", "touchpoints"),
        # An operator's proposed review, grounded on the person's persisted
        # assessment, is the intervention record and its audit history.
        # The person's reported X follows (person -> friend -> friend of
        # friend) are a bounded observed FOLLOWS path beside the assessment.
        "risk360": ("audit_history", "evidence_trace", "interventions", "propagation_paths",
                    "risk_summary"),
        # Each behavioral-engine signal records the analytics events it read;
        # every one is found for the person in the tenant (evidence_trace).
        # No event was recorded for the person after the scan (freshness).
        "signals360": ("classification", "evidence_trace", "freshness", "linked_entities",
                       "normalization", "signal_summary", "source_inventory"),
    },
    "social": {
        # Imported follows between bound people promoted to governed FOLLOWS
        # edges; Alice -> Bob -> Carol is a bounded observed two-hop path.
        # The tenant operator's authenticated assertion that Bob trusts Alice
        # is the directional trust edge on Alice. influence_paths: each promoted
        # FOLLOWS edge is measured (M7 relationship fidelity, staging shadow mode)
        # on its own follow evidence, so every hop of Alice -> Bob -> Carol
        # carries a bound measurement. risk_edges: two app users sign in on
        # one device from the web and iOS apps; the two independent surfaces
        # promote SHARES_RISK_CONTEXT_WITH between them, and each person's
        # identity risk signal cites that edge's own sign-in events.
        "social360": ("communities", "evidence_trace", "influence_paths", "multi_hop_paths",
                      "relationship_map", "risk_edges", "trust_edges"),
        # financial_contagion: Alice -> Bob -> Carol -> Alice transfers close
        # a cycle; the traced cycle path and each person on it carry derived
        # transaction risk citing the three exact transfers, after analytics
        # consent for every path entity (correlated, never causal).
        "risk360": ("financial_contagion",),
    },
    "provider": {
        "account360": ("evidence_trace",),
        # risk: the processor's chargeback is observed payment risk on the
        # catalog product the disputed order named; an exact, complete read is
        # available with freshness/history/causality disclosed.
        # availability_price: TikTok Shop's product snapshot reports the
        # kettle's one SKU at 39.00 USD with stock, kept on its offer revision.
        # intent: a signed-in tenant user declares purchase intent for that
        # kettle through POST /v1/commerce/intents (IG_COMMERCE_LAYER).
        "commerce360": ("availability_price", "intent", "risk"),
        # risk: the provider escalated the ticket before resolving it, an
        # observed operational Risk360 signal assessed on the exact case.
        # sla: a tenant-adopted provider policy binds the ticket's reported
        # first-response timer; journey_links: the provider links the ticket
        # to the buyer's compiled journey; conversation_history: the ticket's
        # provider reports the buyer's message on the exact case connection
        # and source case id; participants: that message carries the
        # provider's signed roster for the ticket thread on the connection's
        # selected account.
        "support360": (
            "agents", "callbacks", "case_summary", "conversation_history",
            "evidence_trace", "journey_links", "participants", "resolution", "risk", "sla",
        ),
        # social_contagion: the tenant asserts that the buyer's chargeback
        # reached them over an observed FOLLOWS path (friend-of-friend ->
        # friend -> buyer), citing the provider source observation; both
        # lenses render it as correlated, never causal.
        # propagation: read from the friend-of-friend, the observed FOLLOWS
        # path is exact, untruncated, certified for propagation analysis and
        # in source-time order; component measurements stay a disclosed limit.
        # source_trust: the shop's webhook source delivered two orders and one
        # duplicate; the bridge recorded each outcome and the source's
        # reliability evaluation (reliable, three outcomes) is read back.
        "risk360": ("social_contagion", "source_trust"),
        "social360": ("propagation", "social_contagion"),
    },
}

#: Unmarked required slots no scenario proves yet (may only shrink). The
#: gap/disclosure split moved disclosure-only slots here: their limits are now
#: disclosed rather than blocking, so each waits for a seeded proof like any
#: other unmarked slot.
AWAITING_PROOF: dict[str, tuple[str, ...]] = {
    # likely_next_states waits for a real churn/journey model trained and
    # promoted through model governance; a seeded or heuristic stand-in would
    # not be a prediction (decided 2026-12-10).
    "profile360": (
        'likely_next_states',
    ),
}


def proven_slots() -> set[tuple[str, str]]:
    return {(surface, slot) for surfaces in PROOFS.values()
            for surface, slots in surfaces.items() for slot in slots}


def assert_proofs(journey_name: str, frames: dict[str, list[dict[str, Any]]]) -> None:
    """Assert every slot this journey proves is ``available`` in its frames."""
    by_surface: dict[str, dict[str, str]] = {}
    for key, slots in frames.items():
        surface = key.split(":", 1)[0]
        bucket = by_surface.setdefault(surface, {})
        for slot in slots:
            if slot.get("state") == "available" or slot["id"] not in bucket:
                bucket[slot["id"]] = slot.get("state")
    failures = [
        f"{surface}.{slot}={by_surface.get(surface, {}).get(slot, 'not_read')}"
        for surface, slots in PROOFS[journey_name].items() for slot in slots
        if by_surface.get(surface, {}).get(slot) != "available"
    ]
    assert not failures, f"{journey_name} no longer proves: {failures}"

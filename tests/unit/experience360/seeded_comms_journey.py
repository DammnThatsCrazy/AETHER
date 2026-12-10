"""Seeded email campaign communications journey, driven only through public routes.

Run as a script. It boots ``main.app`` with the staging release flag set plus
staging's credential-gated provider flags and task settings on local in-memory
storage (``seeded_commerce_slots_journey._apply_flags``), then walks what a
tenant observing an ESP email campaign does:

1. signs in (loopback development session) on a plan that includes campaigns;
2. creates a campaign (``POST /v1/campaigns``) and records the recipient's
   consent;
3. sends the recipient's web session through ``POST /v1/batch`` (identify and
   the campaign landing page) and resolves the canonical profile;
4. delivers the ESP's profile record to ``POST /v1/comms/webhook`` (identity
   evidence only) and resolves the provisional provider identity to the
   canonical profile (``POST /v1/comms/identities/{id}/resolve``), then records
   the recipient's email marketing opt-in for that profile;
5. delivers the ESP's observed lifecycle for one campaign email (sent,
   delivered, opened, clicked) to ``POST /v1/comms/webhook``;
6. reads Communications 360 (campaign and message) and Campaign 360.

No message is sent anywhere: Aether only observes. Under staging's connector
consent enforcement a communication is admitted only for a recipient with a
verified provider identity binding and a consent receipt, so the journey
exercises exactly that path. It prints one JSON document with each slot's
state, reason codes and evidence count.
"""

from __future__ import annotations

import json
import os
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from seeded_agentic_journey import TENANT  # noqa: E402
from seeded_commerce_slots_journey import _apply_flags, _slots  # noqa: E402
from seeded_profile_journey import _compiled_journey_id  # noqa: E402

# WORLD_USER (world_probe.py) makes every journey act for one shared person.
USER = os.environ.get("WORLD_USER", "seed-comms-recipient-1")
ANONYMOUS = "seed-comms-anon-1"
SESSION = "seed-comms-session-1"
RECIPIENT = "seed-recipient@example.com"
ORGANIZATION = "seed-comms-org"
MESSAGE = "seed-klaviyo-message-1"
THREAD = "seed-klaviyo-thread-1"
CONVERSATION = "seed-comms-conversation-1"
REPLY = "seed-klaviyo-reply-1"
EXTERNAL_CAMPAIGN = "seed-klaviyo-campaign-1"
UTM = {"utm_source": "klaviyo", "utm_medium": "email", "utm_campaign": "seed-comms-winback"}
CONSENT_PURPOSES = ["analytics", "marketing", "personalization"]
PROVIDER = "klaviyo"
PROVIDER_ACCOUNT = "seed-klaviyo-account-1"
PROVIDER_PROFILE = "seed-klaviyo-profile-1"
AGENT_ENTITY = "seed-comms-agent-1"
AGENT_PROFILE = "seed-klaviyo-agent-profile-1"
DELEGATION_REF = "seed-klaviyo-delegation-1"
LIFECYCLE = (
    ("evt-sent", "email_sent", "2026-11-25T08:00:00+00:00"),
    ("evt-delivered", "email_delivered", "2026-11-25T08:00:05+00:00"),
    ("evt-opened", "email_opened", "2026-11-25T08:10:00+00:00"),
    ("evt-clicked", "email_clicked", "2026-11-25T08:11:00+00:00"),
)


def _sdk_context(campaign_id: str, sequence: int, page: dict) -> dict:
    return {
        "library": {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"},
        "surface": "web", "schemaVersion": "1.0.0",
        "sequence": {"event": sequence, "session": 1}, "page": page,
        "consent": {"purposes": CONSENT_PURPOSES},
        "locale": "en-US", "timezone": "UTC", "utcOffsetMinutes": 0,
        "timeZoneSource": "device", "clockSource": "device",
        "campaign": {"source": UTM["utm_source"], "medium": UTM["utm_medium"],
                     "campaign": UTM["utm_campaign"], "canonicalCampaignId": campaign_id},
        "acquisitionEvidence": {"utmSource": UTM["utm_source"], "utmMedium": UTM["utm_medium"],
                                "utmCampaign": UTM["utm_campaign"],
                                "canonicalCampaignId": campaign_id,
                                "landingPage": page["url"]},
    }


def _wait_for_outbox(repos) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        outbox = repos._IN_MEMORY_STORES.get("event_outbox", {})
        if outbox and all(row.get("status") in {"published", "dead_letter"} for row in outbox.values()):
            break
        time.sleep(0.25)
    time.sleep(3.0)



def _settled_journey_steps(call, journey_id: str) -> list[dict]:
    """The journey's steps once two reads a rebuild window apart agree."""
    deadline = time.monotonic() + 20
    previous = None
    steps: list[dict] = []
    while time.monotonic() < deadline:
        steps = call("GET", f"/v1/journeys/{journey_id}/steps").get("data") or []
        current = tuple(sorted(str(step.get("step_id")) for step in steps))
        if current and current == previous:
            return steps
        previous = current
        time.sleep(2.0)
    return steps

def _journey() -> dict:
    from fastapi.testclient import TestClient

    import main
    import repositories.repos as repos
    from repositories.repos import AdminRepository

    steps: list[dict] = []
    frames: dict[str, list[dict]] = {}
    diagnostics: dict = {}
    with TestClient(main.app, base_url="https://testserver") as client:

        def call(method: str, path: str, body: dict | None = None) -> dict:
            response = client.request(method, path, json=body)
            steps.append({"step": f"{method} {path}", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"{method} {path}", "status": response.status_code,
                    "body": response.text[:800], "steps": steps,
                }))
            return response.json() if response.content else {}

        def call_signed(secret: str, path: str, body: dict) -> dict:
            from governance.security.integration_security import sign_payload

            raw = json.dumps(body).encode()
            response = client.request("POST", path, content=raw, headers={
                **sign_payload(secret, raw), "Content-Type": "application/json",
            })
            steps.append({"step": f"POST {path} (signed)", "status": response.status_code})
            if response.status_code >= 300:
                raise SystemExit(json.dumps({
                    "failed_step": f"POST {path} (signed)", "status": response.status_code,
                    "body": response.text[:800], "steps": steps,
                }))
            return response.json()

        call("POST", "/v1/auth/development-session")
        client.portal.call(lambda: AdminRepository().update(TENANT, {"plan_tier": "gamma"}))
        campaign_id = call("POST", "/v1/campaigns", {
            "name": "Seed winback", "channel": "email",
            "start_date": "2026-11-01", "budget_usd": 300.0, "utm_params": UTM,
        })["data"]["campaign_id"]
        call("POST", "/v1/consent/records", {
            "anonymous_id": ANONYMOUS, "user_id": USER, "purposes": CONSENT_PURPOSES,
            "granted": True, "source": "seeded_comms_journey", "mode": "opt_in",
            "idempotency_key": "seed-comms-consent-1",
        })
        # The recipient's web session through the SDK: identify, then the
        # campaign landing page (the email's click-through).
        landing = {"url": "https://seed-comms.example/winback?utm_source=klaviyo&utm_medium=email"
                          "&utm_campaign=seed-comms-winback", "path": "/winback", "title": "Winback"}
        sdk = call("POST", "/v1/batch", {
            "sentAt": "2026-11-25T08:12:05.000Z",
            "batch": [
                {"id": f"seed-comms-sdk-{index}", "type": kind, "timestamp": at,
                 "sessionId": SESSION, "anonymousId": ANONYMOUS, "userId": USER,
                 "properties": props, "context": _sdk_context(campaign_id, index + 1, landing)}
                for index, (kind, at, props) in enumerate((
                    ("identify", "2026-11-25T08:11:30.000Z", {"traits": {"name": "Seed recipient"}}),
                    ("page", "2026-11-25T08:11:40.000Z", {"url": landing["url"]}),
                ))
            ],
        })
        diagnostics["sdk_accepted"] = sdk.get("accepted")
        _wait_for_outbox(repos)
        profile_id = (call("POST", "/v1/profile/resolve", {"user_id": USER}).get("data") or {}) \
            .get("canonical_entity_id")

        # The ESP's profile record is identity evidence; the tenant resolves the
        # provisional provider identity to the recipient's canonical profile.
        call("POST", "/v1/comms/webhook", {"provider": PROVIDER, "events": [{
            "event_type": f"{PROVIDER}.profile", "external_id": PROVIDER_PROFILE,
            "occurred_at": "2026-11-25T07:59:00+00:00",
            "properties": {"provider": PROVIDER, "provider_account_id": PROVIDER_ACCOUNT,
                           "provider_profile_id": PROVIDER_PROFILE, "recipient_email": RECIPIENT},
        }]})
        provisional = call("GET", "/v1/comms/identities/provisional")["data"]["items"]
        identity_id = next(row["identity_id"] for row in provisional
                           if row.get("provider_profile_id") == PROVIDER_PROFILE)
        call("POST", f"/v1/comms/identities/{identity_id}/resolve",
             {"canonical_entity_id": profile_id})
        # The tenant's sending agent writes on the recipient's behalf: its ESP
        # sender profile resolves to an agent entity, and the recipient's
        # delegation grants it communication.author on this thread.
        call("POST", "/v1/entities", {"entity_id": AGENT_ENTITY, "entity_type": "agent",
                                      "display_name": "Seed sending agent"})
        call("POST", "/v1/comms/webhook", {"provider": PROVIDER, "events": [{
            "event_type": f"{PROVIDER}.profile", "external_id": AGENT_PROFILE,
            "occurred_at": "2026-11-25T07:59:30+00:00",
            "properties": {"provider": PROVIDER, "provider_account_id": PROVIDER_ACCOUNT,
                           "provider_profile_id": AGENT_PROFILE,
                           "recipient_email": "agent@seed.example"},
        }]})
        provisional = call("GET", "/v1/comms/identities/provisional")["data"]["items"]
        agent_identity_id = next(row["identity_id"] for row in provisional
                                 if row.get("provider_profile_id") == AGENT_PROFILE)
        call("POST", f"/v1/comms/identities/{agent_identity_id}/resolve",
             {"canonical_entity_id": AGENT_ENTITY})
        call("POST", "/v1/delegations", {
            "grantor_entity_id": profile_id, "grantee_entity_id": AGENT_ENTITY,
            "scope": {"actions": ["communication.author"],
                      "resources": [f"communication:{PROVIDER}:{PROVIDER_ACCOUNT}:{THREAD}"]},
            "starts_at": "2026-11-25T08:00:00+00:00",
            "metadata": {"provider": PROVIDER, "provider_account_id": PROVIDER_ACCOUNT,
                         "provider_delegation_ref": DELEGATION_REF},
        })
        # The recipient's email marketing opt-in, recorded for the canonical
        # person the communication consent gate evaluates.
        call("POST", "/v1/consent/records", {
            "user_id": profile_id, "purposes": ["marketing"], "granted": True,
            "source": "seeded_comms_journey_email_opt_in", "mode": "opt_in",
            "idempotency_key": "seed-comms-consent-email-1",
        })

        # The ESP's observed lifecycle for one campaign email, delivered to the
        # tenant's communication webhook (observation only; nothing is sent).
        comms = call("POST", "/v1/comms/webhook", {
            "provider": PROVIDER,
            "events": [
                {"event_type": event_type, "external_id": f"seed-{event_id}", "occurred_at": at,
                 "properties": {
                     "provider": PROVIDER, "provider_account_id": PROVIDER_ACCOUNT,
                     "provider_event_id": f"seed-{event_id}",
                     "provider_profile_id": PROVIDER_PROFILE,
                     "recipient_email": RECIPIENT, "external_campaign_id": EXTERNAL_CAMPAIGN,
                     "external_message_id": MESSAGE, "external_thread_id": THREAD,
                     "campaign_id": campaign_id,
                     "channel": "email", "message_category": "marketing",
                     **({"link_id": "https://seed-comms.example/winback"}
                        if event_type == "email_clicked" else {}),
                 }}
                for event_id, event_type, at in LIFECYCLE
            ],
        })["data"]
        diagnostics["comms_webhook"] = comms
        _wait_for_outbox(repos)

        # The person also allows analytics, and a later campaign email to the
        # same bound address hard-bounces: observed communication risk on the
        # recipient, read under that current analytics consent (risk_flags).
        call("POST", "/v1/consent/records", {
            "user_id": profile_id, "purposes": ["analytics"], "granted": True,
            "source": "seeded_comms_journey_analytics_opt_in", "mode": "opt_in",
            "idempotency_key": "seed-comms-consent-analytics-1",
        })
        bounce = call("POST", "/v1/comms/webhook", {
            "provider": PROVIDER,
            "events": [{
                "event_type": "email_bounced", "external_id": "seed-evt-bounced",
                "occurred_at": "2026-11-26T08:00:05+00:00",
                "properties": {
                    "provider": PROVIDER, "provider_account_id": PROVIDER_ACCOUNT,
                    "provider_event_id": "seed-evt-bounced",
                    "provider_profile_id": PROVIDER_PROFILE,
                    "recipient_email": RECIPIENT, "external_campaign_id": EXTERNAL_CAMPAIGN,
                    "external_message_id": "seed-comms-message-2",
                    "campaign_id": campaign_id, "bounce_type": "hard",
                    "channel": "email", "message_category": "marketing",
                },
            }],
        })["data"]
        diagnostics["comms_bounce"] = bounce
        _wait_for_outbox(repos)
        # The tenant's alerting flags that bounce as an anomaly on the
        # recipient: a Gold anomaly_alert citing the persisted bounce
        # RiskSignal, whose single event reference the lake route verifies.
        bounce_signal = next((
            row for row in repos._IN_MEMORY_STORES.get("risk_signals", {}).values()
            if row.get("tenant_id") == TENANT and row.get("source") == "provider.email_hard_bounce"
        ), None)
        diagnostics["bounce_signal_found"] = bool(bounce_signal)
        recipient_entity = bounce_signal.get("subject_id") if bounce_signal else None
        if bounce_signal:
            diagnostics["anomaly_alert"] = call("POST", "/v1/lake/materialize", {
                "domain": "identity", "metric_name": "anomaly_alert",
                "entity_type": "entity", "entity_id": recipient_entity,
                "value": {"alert": "hard_bounce_on_bound_address"},
                "dimensions": {"risk_signal_id": bounce_signal["signal_id"]},
                "source_tag": "seeded_comms_journey_alerting",
            })["data"]

        # The tenant admin mints the webhook signing secret (shown once); from
        # then on deliveries are signed, and a signed delivery may carry the
        # provider's participant roster for the thread: who took part, the
        # canonical conversation it belongs to, and its explicit context (the
        # campaign, the recipient's profile and the journey they are on).
        secret = call("POST", "/v1/comms/webhook-secret")["data"]["webhook_secret"]
        journey_id = _compiled_journey_id(client, profile_id, diagnostics)
        diagnostics["journey_id_found"] = bool(journey_id)
        # The recipient's web session formed a session episode on the journey
        # compiled under their SDK user id; the Journey page lists it.
        session_journey_id = _compiled_journey_id(client, USER, {})
        episode_ids: list[str] = []
        if session_journey_id:
            session_journey = call("POST", "/v1/experience360/frames", {
                "surfaceId": "journey360", "subject": {"kind": "journey", "id": session_journey_id},
            })
            episode_ids = sorted({
                episode.get("episodeId")
                for slot in session_journey["slots"] if slot["id"] == "episodes"
                for section in ((slot.get("content") or {}).get("sections") or [])
                for episode in ((section.get("content") or {}).get("episodes") or [])
                if episode.get("episodeId")
            })[:1]
        diagnostics["episode_found"] = bool(episode_ids)
        observed = "2026-11-25T08:11:30+00:00"

        def evidence(ref: str) -> dict:
            return {"id": ref, "type": "event", "source": PROVIDER, "observedAt": observed}

        roster = {
            "conversation_id": THREAD, "provider_account_id": PROVIDER_ACCOUNT,
            "completeness_state": "complete", "expected_binding_count": 2,
            "completeness_evidence_refs": [evidence("seed-roster-snapshot-1")],
            "bindings": [{
                "binding_id": "seed-binding-recipient-1",
                "source_identity": {"provider_profile_id": PROVIDER_PROFILE},
                "role": "actor", "valid_from": "2026-11-25T08:00:00+00:00",
                "evidence_refs": [evidence("seed-roster-role-1")],
            }, {
                "binding_id": "seed-binding-agent-author-1",
                "source_identity": {"provider_profile_id": AGENT_PROFILE},
                "role": "author", "valid_from": "2026-11-25T08:00:00+00:00",
                "principal_source_identity": {"provider_profile_id": PROVIDER_PROFILE},
                "provider_delegation_ref": DELEGATION_REF,
                "evidence_refs": [evidence("seed-roster-role-2")],
            }],
            "membership": {"conversation_id": CONVERSATION, "external_thread_id": THREAD,
                           "evidence_refs": [evidence("seed-roster-membership-1")]},
            "context_links": {
                "campaign_id": campaign_id, "profile_ids": [profile_id],
                **({"journey_ids": [journey_id]} if journey_id else {}),
                **({"episode_ids": episode_ids} if episode_ids else {}),
                "evidence_refs": [evidence("seed-roster-context-1")],
            },
        }
        signed = call_signed(secret, "/v1/comms/webhook", {"provider": PROVIDER, "events": [{
            "event_type": "email_opened", "external_id": "seed-evt-roster",
            "occurred_at": observed,
            "properties": {
                "provider": PROVIDER, "provider_account_id": PROVIDER_ACCOUNT,
                "provider_event_id": "seed-evt-roster", "provider_profile_id": PROVIDER_PROFILE,
                "recipient_email": RECIPIENT, "external_campaign_id": EXTERNAL_CAMPAIGN,
                "external_message_id": MESSAGE, "external_thread_id": THREAD,
                "campaign_id": campaign_id, "channel": "email", "message_category": "marketing",
            },
            "participant_roster": roster,
        }]})["data"]
        diagnostics["signed_roster_webhook"] = signed
        # The recipient answers: the ESP's inbound parse reports the reply's
        # In-Reply-To (the campaign email) and the sender's provider profile.
        replies = call("POST", "/v1/comms/replies", {"provider": PROVIDER, "replies": [{
            "from": RECIPIENT, "message_id": REPLY, "in_reply_to": MESSAGE,
            "provider_thread_id": THREAD, "provider_account_id": PROVIDER_ACCOUNT,
            "provider_profile_id": PROVIDER_PROFILE, "received_at": "2026-11-25T09:00:00+00:00",
        }]})["data"]
        diagnostics["replies"] = replies
        _wait_for_outbox(repos)
        if journey_id:
            # The tenant's operator recommends a follow-up on the journey's
            # current version, citing the step it responds to. The intent is
            # recorded only; it cannot dispatch anything.
            # Journey rebuilds are debounced, so a late rebuild (the reply's
            # step) could move the current version after the intent is
            # recorded. Wait until the step set holds still across a rebuild
            # window before citing it.
            journey_steps = _settled_journey_steps(call, journey_id)
            step_ids = [step["step_id"] for step in journey_steps if step.get("step_id")][:1]
            if step_ids:
                intent = call("POST", f"/v1/journeys/{journey_id}/action-intents", {
                    "recommendation_id": "seed-rec-follow-up-1",
                    "action_key": "send_follow_up", "action_type": "send_message",
                    "label": "Send a follow-up to the replying recipient",
                    "step_ids": step_ids,
                })
                diagnostics["action_intent_recorded"] = bool((intent.get("data") or {}).get("record_id"))
        # The recipient is the only member of a customer organization: the
        # tenant registers the organization and records the human MEMBER_OF
        # edge, so Account 360 joins the member's own consent-bound messages.
        from repositories.repos import EntityRepository

        call("POST", "/v1/entities", {"entity_id": ORGANIZATION, "entity_type": "organization",
                                      "display_name": "Seed comms customer"})
        if profile_id:
            if not client.portal.call(lambda: EntityRepository().find_by_id(profile_id)):
                call("POST", "/v1/entities", {"entity_id": profile_id, "entity_type": "human",
                                              "display_name": "Seed recipient"})
            call("POST", f"/v1/entities/{profile_id}/membership",
                 {"organization_entity_id": ORGANIZATION, "role": "owner"})
        reads = [
            ("account360", "account360", "entity", ORGANIZATION),
            ("communications360:campaign", "communications360", "campaign", campaign_id),
            ("communications360:message", "communications360", "message", MESSAGE),
            ("campaign360", "campaign360", "campaign", campaign_id),
            # The recipient's own views: their communications and the message
            # participants, consent policy and reply events seen from them.
            ("communications360:recipient", "communications360", "profile", profile_id),
            ("communications360:thread", "communications360", "thread", THREAD),
            ("profile360:recipient", "profile360", "entity", profile_id),
            ("communications360:conversation", "communications360", "thread", CONVERSATION),
            ("communications360:reply", "communications360", "message", REPLY),
            # The delegated sending agent's own view: its author bindings and
            # their event-time delegation decisions.
            ("communications360:agent", "communications360", "agent", AGENT_ENTITY),
        ]
        if recipient_entity:
            reads.append(("risk360:recipient", "risk360", "entity", recipient_entity))
        if journey_id:
            reads.append(("communications360:journey", "communications360", "journey", journey_id))
            reads.append(("journey360", "journey360", "journey", journey_id))
        for episode_id in episode_ids:
            reads.append(("communications360:episode", "communications360", "episode", episode_id))
            reads.append(("episode360", "episode360", "episode", episode_id))
        for key, surface, kind, subject_id in reads:
            frame = call("POST", "/v1/experience360/frames",
                         {"surfaceId": surface, "subject": {"kind": kind, "id": subject_id}})
            frames[key] = _slots(frame)
            if key == "campaign360":
                touchpoints = next(slot for slot in frame["slots"] if slot["id"] == "touchpoints")
                diagnostics["touchpoint_sections"] = sorted(
                    (section.get("projectionId"), section.get("sectionId"), section.get("state"))
                    for section in (touchpoints.get("content") or {}).get("sections", [])
                )
    return {"steps": steps, "campaign_id": campaign_id,
            "diagnostics": diagnostics, "frames": frames}


if __name__ == "__main__":
    _apply_flags()
    logging.disable(logging.WARNING)
    print("SEEDED_JOURNEY_RESULT " + json.dumps(_journey(), default=str))

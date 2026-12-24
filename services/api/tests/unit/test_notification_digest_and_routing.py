"""Digest schedule, tenant exemptions and policy-routed channel selection."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from journeys.notification_intelligence.models import UpdateConfigRequest
from journeys.notification_intelligence.quiet_hours import evaluate_digest, evaluate_quiet_hours, exemptions


def _utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def _digest(**over):
    return {"timezone": "America/New_York", "digest": {"enabled": True, "frequency": "daily", "send_time": "08:00", **over}}


def test_daily_digest_holds_until_the_next_local_send_time():
    # Queued 23:00 UTC Jan 14 = 18:00 New York: next 08:00 NY is 13:00 UTC Jan 15.
    d = evaluate_digest(_digest(), severity="P3", channel="slack", queued_at="2026-01-14T23:00:00Z", now=_utc(2026, 1, 14, 23, 0))
    assert d.reason == "digest" and d.hold_until == _utc(2026, 1, 15, 13, 0)


def test_digest_send_time_follows_dst():
    # 08:00 New York is 12:00 UTC in July (EDT).
    d = evaluate_digest(_digest(), severity="info", channel="slack", queued_at="2026-07-14T23:00:00Z", now=_utc(2026, 7, 14, 23))
    assert d.hold_until == _utc(2026, 7, 15, 12, 0)


def test_a_held_job_is_released_at_its_digest_time_not_pushed_to_the_next():
    queued = "2026-01-14T23:00:00Z"
    later = evaluate_digest(_digest(), severity="P3", channel="slack", queued_at=queued, now=_utc(2026, 1, 15, 13, 1))
    assert later.reason == "digest_due" and not later.held


def test_weekly_digest_goes_out_on_its_day():
    # Wed Jan 14 2026 -> next Monday is Jan 19, 08:00 NY = 13:00 UTC.
    d = evaluate_digest(_digest(frequency="weekly"), severity="P3", channel="slack",
                        queued_at="2026-01-14T15:00:00Z", now=_utc(2026, 1, 14, 15))
    assert d.hold_until == _utc(2026, 1, 19, 13, 0)
    f = evaluate_digest(_digest(frequency="weekly", day="friday"), severity="P3", channel="slack",
                        queued_at="2026-01-14T15:00:00Z", now=_utc(2026, 1, 14, 15))
    assert f.hold_until == _utc(2026, 1, 16, 13, 0)


def test_urgent_machine_and_exempt_notifications_skip_the_digest():
    q, now = "2026-01-14T15:00:00Z", _utc(2026, 1, 14, 15)
    assert evaluate_digest(_digest(), severity="P1", channel="slack", queued_at=q, now=now).reason == "not_digested_severity"
    assert evaluate_digest(_digest(), severity="P3", channel="webhook", queued_at=q, now=now).reason == "machine_channel"
    cfg = {**_digest(), "quiet_hours_exemptions": {"channels": ["telegram"]}}
    assert evaluate_digest(cfg, severity="P3", channel="telegram", queued_at=q, now=now).reason == "exempt_channel"


def test_unreadable_digest_or_queue_time_delivers_now():
    now = _utc(2026, 1, 14, 15)
    assert not evaluate_digest(_digest(send_time="25:00"), severity="P3", channel="slack", queued_at="2026-01-14T15:00:00Z", now=now).held
    assert evaluate_digest(_digest(), severity="P3", channel="slack", queued_at=None, now=now).reason == "unknown_queue_time"
    assert evaluate_digest({"digest": {"enabled": False}}, severity="P3", channel="slack", queued_at=None, now=now).reason == "no_digest"


def test_p0_and_webhook_are_a_floor_tenants_can_add_to_but_not_remove():
    sev, ch = exemptions({"quiet_hours_exemptions": {"severities": ["p1"], "channels": ["Discord"]}})
    assert sev == {"P0", "P1"} and ch == {"webhook", "discord"}
    sev, ch = exemptions({"quiet_hours_exemptions": {"severities": [], "channels": []}})
    assert sev == {"P0"} and ch == {"webhook"}
    cfg = {"quiet_hours": {"start": "00:00", "end": "23:59"}, "timezone": "UTC",
           "quiet_hours_exemptions": {"severities": ["P1"]}}
    assert evaluate_quiet_hours(cfg, severity="P1", channel="slack", now=_utc(2026, 1, 14, 12)).reason == "exempt_severity"
    assert evaluate_quiet_hours(cfg, severity="P2", channel="slack", now=_utc(2026, 1, 14, 12)).held


@pytest.mark.parametrize("body", [
    {"timezone": "EST5"},
    {"timezone": "Mars/Olympus"},
    {"digest": {"enabled": True, "frequency": "hourly", "send_time": "08:00"}},
    {"digest": {"enabled": True, "send_time": "8am"}},
    {"digest": {"enabled": True, "send_time": "08:00", "day": "someday"}},
    {"quiet_hours_exemptions": {"severities": ["P9"]}},
    {"quiet_hours_exemptions": {"channels": ["carrier-pigeon"]}},
    {"quiet_hours_exemptions": {"people": ["x"]}},
])
def test_settings_the_worker_could_not_read_are_refused(body):
    with pytest.raises(ValidationError):
        UpdateConfigRequest(**body)


def test_valid_settings_are_accepted():
    UpdateConfigRequest(timezone="Europe/Paris", digest={"enabled": True, "frequency": "weekly", "send_time": "09:30", "day": "Friday"},
                        quiet_hours_exemptions={"severities": ["P1"], "channels": ["telegram"]})
    UpdateConfigRequest(digest={"enabled": False})


# ── Channel selection at job creation ───────────────────────────────────────

class _Channels:
    def __init__(self, rows):
        self.rows = rows

    async def list_for_tenant(self, tenant_id, active_only=True):
        return self.rows


def _notif(severity):
    from journeys.notification_intelligence.models import IntelligenceNotificationEvent, NotificationSeverity

    return IntelligenceNotificationEvent(
        tenant_id="t1", source_topic="test", severity=NotificationSeverity(severity),
        notification_class="alert", title="Spike", deduplication_key=f"k-{severity}",
        idempotency_key=f"i-{severity}", source_event_id="e1", body="b", what="w", why="y", impact="i",
    )


@pytest.mark.asyncio
async def test_job_creation_keeps_only_channels_the_policy_routes_for_the_severity(monkeypatch):
    import repositories.repos as repos
    from journeys.notification_intelligence.consumer import _create_notification_delivery_jobs
    from journeys.notification_intelligence.policy_engine import PolicyEngine
    from repositories.delivery_repos import DeliveryIntentRepository, DeliveryJobRepository

    rows = [
        {"id": "slack-1", "tenant_id": "t1", "channel_type": "slack", "channel_config": {}},
        {"id": "discord-1", "tenant_id": "t1", "channel_type": "discord", "channel_config": {}},
        {"id": "inapp-1", "tenant_id": "t1", "channel_type": "notification", "channel_config": {}},
    ]
    monkeypatch.setattr(repos, "UserNotificationChannelRepository", lambda: _Channels(rows))
    jobs, intents = DeliveryJobRepository(), DeliveryIntentRepository()
    routing = await _create_notification_delivery_jobs(
        _notif("P3"), intent_repo=intents, job_repo=jobs,
        policy_channels=PolicyEngine._channels_for_severity("P3", None),
    )
    assert {s["channel_id"] for s in routing["selected"]} == {"slack-1", "inapp-1"}
    assert routing["suppressed"] == [
        {"channel_id": "discord-1", "channel_type": "discord", "reason": "policy_excludes_channel_for_severity"}
    ]
    assert routing["outcome"] == "queued"
    created = await jobs.find_many(limit=10)
    assert sorted(j["provider_adapter"] for j in created) == ["notification", "slack"]
    intent = (await intents.find_many(limit=10))[0]
    assert intent["metadata"]["routing"]["suppressed"][0]["channel_id"] == "discord-1"


@pytest.mark.asyncio
async def test_info_notifications_get_their_own_priority(monkeypatch):
    import repositories.repos as repos
    from journeys.notification_intelligence.consumer import _create_notification_delivery_jobs
    from repositories.delivery_repos import DeliveryIntentRepository, DeliveryJobRepository

    monkeypatch.setattr(repos, "UserNotificationChannelRepository",
                        lambda: _Channels([{"id": "s", "tenant_id": "t1", "channel_type": "slack", "channel_config": {}}]))
    jobs = DeliveryJobRepository()
    await _create_notification_delivery_jobs(_notif("info"), intent_repo=DeliveryIntentRepository(), job_repo=jobs,
                                             policy_channels=["slack"])
    from actions.delivery.models import DeliveryJobPriority

    assert (await jobs.find_many(limit=1))[0]["priority"] == DeliveryJobPriority.INFO.value

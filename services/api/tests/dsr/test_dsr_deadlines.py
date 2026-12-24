"""Data subject request deadlines: every request gets one, overdue ones show,
non-erasure requests can be closed, and an extension is allowed once."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

os.environ.setdefault("AETHER_ENV", "local")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from governance.consent import dsr_deadlines  # noqa: E402
from governance.consent.routes import (  # noqa: E402
    DataSubjectRequest, DsrClose, DsrExtend, close_dsr, extend_dsr, list_dsrs, submit_dsr,
)
from repositories.repos import ConsentRepository, reset_in_memory_stores  # noqa: E402
from shared.common.common import BadRequestError, NotFoundError  # noqa: E402

TENANT = "tenant-dsr-deadlines"


@pytest.fixture(autouse=True)
def _isolate():
    reset_in_memory_stores()
    yield
    reset_in_memory_stores()


class _Producer:
    async def publish(self, event) -> None:
        return None


def _request(tenant_id: str = TENANT) -> MagicMock:
    req = MagicMock()
    req.state.tenant.tenant_id = tenant_id
    req.state.tenant.user_id = "op-1"
    req.state.tenant.require_permission = MagicMock()
    return req


async def _submit(request_type: str = "access", jurisdiction: str | None = None) -> dict:
    body = DataSubjectRequest(user_id="u1", request_type=request_type, jurisdiction=jurisdiction)
    return (await submit_dsr(body, _request(), producer=_Producer()))["data"]


# --- the rules -------------------------------------------------------------------

@pytest.mark.parametrize("law,request_type,submitted,expected", [
    ("GDPR", "access", "2026-01-31T10:00:00+00:00", "2026-02-28T10:00:00+00:00"),
    ("UK GDPR", "erasure", "2026-03-15T00:00:00+00:00", "2026-04-15T00:00:00+00:00"),
    ("CCPA", "access", "2026-03-01T00:00:00+00:00", "2026-04-15T00:00:00+00:00"),
    ("LGPD", "access", "2026-03-01T00:00:00+00:00", "2026-03-16T00:00:00+00:00"),
    (None, "access", "2026-12-31T00:00:00+00:00", "2027-01-31T00:00:00+00:00"),
    ("unknown-law", "access", "2026-05-10T00:00:00+00:00", "2026-06-10T00:00:00+00:00"),
])
def test_initial_deadline(law, request_type, submitted, expected):
    out = dsr_deadlines.initial_deadline(submitted, law, request_type)
    assert out["deadline"] == expected


def test_overdue_and_closed_annotation():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    late = {"status": "pending", "deadline": (now - timedelta(days=1)).isoformat()}
    assert dsr_deadlines.annotate(late, now)["overdue"] is True
    closed = {**late, "status": "completed"}
    assert dsr_deadlines.annotate(closed, now)["overdue"] is False
    legacy = {"status": "pending", "deadline": None}
    assert dsr_deadlines.annotate(legacy, now)["overdue"] is None


def test_a_failed_erasure_attempt_stays_on_the_clock():
    """Codex review: a failed attempt is retried, so it is not an answer."""
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    failed = {"status": "failed", "deadline": (now - timedelta(days=1)).isoformat()}
    assert dsr_deadlines.annotate(failed, now)["overdue"] is True
    assert "failed" not in dsr_deadlines.TERMINAL_STATUSES


# --- the routes ------------------------------------------------------------------

async def test_submitted_requests_carry_a_deadline():
    dsr = await _submit("access", "CCPA")
    assert dsr["deadline"]
    assert dsr["deadline_basis"]["jurisdiction"] == "CCPA"


async def test_list_flags_overdue_requests():
    dsr = await _submit("access", "GDPR")
    repo = ConsentRepository()
    await repo.update(f"dsr_{dsr['dsr_id']}", {"deadline": "2020-01-01T00:00:00+00:00"})
    await _submit("access", "GDPR")
    overdue = (await list_dsrs(_request(), overdue=True))["data"]
    assert [d["dsr_id"] for d in overdue] == [dsr["dsr_id"]]
    assert len((await list_dsrs(_request()))["data"]) == 2


async def test_close_an_access_request_stops_the_clock():
    dsr = await _submit("access")
    out = (await close_dsr(dsr["dsr_id"], DsrClose(outcome="completed", note="sent"), _request()))["data"]
    assert out["status"] == "completed" and out["completed_at"] and out["overdue"] is False
    with pytest.raises(BadRequestError):
        await close_dsr(dsr["dsr_id"], DsrClose(outcome="rejected"), _request())


async def test_an_erasure_cannot_be_marked_completed_by_hand(monkeypatch):
    from governance.consent import erasure_fence
    from governance.dsr_propagation.service import dsr_propagation_service
    from workers.jobs import service as jobs

    async def _noop(*a, **k):
        return None

    async def _open(*a, **k):
        return "prop-1"

    class _Jobs:
        async def enqueue(self, *a, **k):
            return {"id": "job-1"}

    monkeypatch.setattr(erasure_fence, "record_erasure_markers", _noop)
    monkeypatch.setattr(dsr_propagation_service, "open_request", _open)
    monkeypatch.setattr(jobs, "get_jobs_service", lambda: _Jobs())
    dsr = await _submit("erasure")
    with pytest.raises(BadRequestError, match="erasure job"):
        await close_dsr(dsr["dsr_id"], DsrClose(outcome="completed"), _request())


async def test_extension_is_allowed_once_and_only_where_the_law_allows():
    dsr = await _submit("access", "GDPR")
    before = dsr["deadline"]
    out = (await extend_dsr(dsr["dsr_id"], DsrExtend(reason="complex request"), _request()))["data"]
    assert out["deadline_basis"]["extended"] is True
    assert out["deadline"] > before
    with pytest.raises(BadRequestError, match="already extended"):
        await extend_dsr(dsr["dsr_id"], DsrExtend(reason="again"), _request())
    lgpd = await _submit("access", "LGPD")
    with pytest.raises(BadRequestError, match="no extension"):
        await extend_dsr(lgpd["dsr_id"], DsrExtend(reason="x"), _request())


async def test_another_tenants_request_is_not_found():
    dsr = await _submit("access")
    with pytest.raises(NotFoundError):
        await close_dsr(dsr["dsr_id"], DsrClose(outcome="completed"), _request("other"))

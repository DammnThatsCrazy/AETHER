"""A fraud decision's review is the human-review evidence for an automated
decision (GDPR Art. 22(3)), so it is attributed to the authenticated caller,
never to a name in the request body."""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("AETHER_ENV", "local")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest  # noqa: E402

from intelligence.fraud import routes  # noqa: E402


class _Repo:
    calls: list[dict] = []

    async def update_review(self, **kwargs):
        _Repo.calls.append(kwargs)
        return {"decision_id": kwargs["decision_id"], **kwargs}


@pytest.fixture(autouse=True)
def _repo(monkeypatch):
    import repositories.repos as repos

    _Repo.calls = []
    monkeypatch.setattr(repos, "FraudDecisionRepository", _Repo)


def _request(user_id="analyst-real"):
    tenant = SimpleNamespace(tenant_id="t1", user_id=user_id, credential_class="api_key",
                             require_permission=MagicMock())
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant))


async def _call(fn, *args):
    out = fn(*args)
    return await out if hasattr(out, "__await__") else out


@pytest.mark.asyncio
async def test_review_ignores_a_body_supplied_reviewer():
    body = routes._DecisionReviewRequest(review_state="review_clear", reviewed_by="someone-else")
    await _call(routes.review_decision.__wrapped__ if hasattr(routes.review_decision, "__wrapped__")
                else routes.review_decision, "d1", body, _request())
    assert _Repo.calls[-1]["reviewed_by"] == "analyst-real"


@pytest.mark.asyncio
async def test_suppress_ignores_a_body_supplied_reviewer_and_credentials_are_named():
    body = routes._DecisionSuppressRequest(reviewed_by="someone-else", suppression_reason="duplicate")
    fn = routes.suppress_decision.__wrapped__ if hasattr(routes.suppress_decision, "__wrapped__") else routes.suppress_decision
    await _call(fn, "d1", body, _request(user_id=None))
    assert _Repo.calls[-1]["reviewed_by"] == "api_key:t1"

"""A publishable key may record a device's consent receipt, never a person's."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from governance.consent import routes
from shared.auth.auth import CREDENTIAL_CLASS_PUBLISHABLE
from shared.common.common import ForbiddenError

T = "t-consent"


def _tenant(credential_class: str):
    return SimpleNamespace(tenant_id=T, credential_class=credential_class)


def _check(credential_class: str, **fields):
    body = routes.ConsentRecord(purposes=["analytics"], granted=True, **fields)
    receipt = routes._normalize_receipt(body, tenant_id=T, effective_mode="opt_in")
    routes._require_device_scope_for_publishable(_tenant(credential_class), body, receipt)


def test_a_publishable_key_records_the_devices_own_receipt():
    _check(CREDENTIAL_CLASS_PUBLISHABLE, anonymous_id="anon-1")


@pytest.mark.parametrize("fields", [
    {"anonymous_id": "anon-1", "user_id": "user-9"},          # names a person
    {"anonymous_id": "anon-1", "subject_id": "user-9"},
    {"user_id": "user-9"},                                    # no device at all
])
def test_a_publishable_key_cannot_record_consent_for_a_person(fields):
    with pytest.raises(ForbiddenError) as raised:
        _check(CREDENTIAL_CLASS_PUBLISHABLE, **fields)
    assert routes.PUBLISHABLE_SUBJECT_REFUSED in str(raised.value)


def test_a_publishable_canonical_receipt_naming_a_person_is_refused_not_rewritten():
    body = routes.ConsentRecord(purposes=["analytics"], anonymous_id="anon-1", user_id="user-9")
    receipt = routes._normalize_receipt(body, tenant_id=T, effective_mode="opt_in")
    canonical = routes.ConsentRecord(canonical_receipt=receipt)
    normalized = routes._normalize_receipt(canonical, tenant_id=T, effective_mode="opt_in")
    with pytest.raises(ForbiddenError):
        routes._require_device_scope_for_publishable(
            _tenant(CREDENTIAL_CLASS_PUBLISHABLE), canonical, normalized)
    assert normalized.subject_id == "user-9"  # evidence untouched


@pytest.mark.parametrize("credential_class", ["legacy", "secret", "session"])
def test_secret_and_session_credentials_still_record_identified_consent(credential_class):
    _check(credential_class, anonymous_id="anon-1", user_id="user-9")
    _check(credential_class, user_id="user-9")


# ── The device receipt covers that device's identified events ───────────────

@pytest.fixture
def _receipts():
    from repositories.repos import reset_in_memory_stores

    reset_in_memory_stores()
    from governance.consent.authority import ConsentReceiptRepository

    yield ConsentReceiptRepository()
    reset_in_memory_stores()


async def _decide(user, anon):
    from governance.consent.authority import evaluate_consent

    return await evaluate_consent(tenant_id=T, subject_id=user, anonymous_id=anon, purpose="analytics")


async def test_a_device_receipt_covers_the_logged_in_persons_events_on_that_device(_receipts):
    await _receipts.record("r-dev", T, "analytics", "granted", anonymous_id="anon-1", mode="opt_in")
    assert (await _decide("user-9", "anon-1"))[0] is True
    # Another device's receipt says nothing about this one.
    assert (await _decide("user-9", "anon-2"))[0] is False


async def test_the_persons_own_receipt_wins_over_the_device(_receipts):
    await _receipts.record("r-dev", T, "analytics", "granted", anonymous_id="anon-1", mode="opt_in")
    await _receipts.record("r-user", T, "analytics", "denied", subject_id="user-9", mode="opt_in")
    allowed, reason = await _decide("user-9", "anon-1")
    assert allowed is False and reason == "consent_denied"


async def test_a_device_receipt_naming_someone_else_never_applies(_receipts):
    await _receipts.record("r-other", T, "analytics", "granted", anonymous_id="anon-1",
                           subject_id="user-other", mode="opt_in")
    assert (await _decide("user-9", "anon-1"))[0] is False

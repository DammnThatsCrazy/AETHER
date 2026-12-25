"""What a refusal says is said once, whichever words the caller passed."""
import pytest

from shared.common.common import NotFoundError, ServiceUnavailableError


@pytest.mark.parametrize("passed, said", [
    ("Campaign", "Campaign not found"),
    ("Team not found: t1", "Team not found: t1"),
    ("Case 'c1' not found", "Case 'c1' not found"),
    ("Thing Not found in this tenant", "Thing Not found in this tenant"),
])
def test_not_found_is_said_once(passed, said):
    assert NotFoundError(passed).message == said


@pytest.mark.parametrize("passed, said", [
    ("Billing", "Billing is temporarily unavailable"),
    ("Canonical model registry is unavailable", "Canonical model registry is unavailable"),
])
def test_unavailable_is_said_once(passed, said):
    assert ServiceUnavailableError(passed).message == said

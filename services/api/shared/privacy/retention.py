"""How long each class of data is kept, in days.

Erasure lives elsewhere: one person's in ``governance/consent/erasure_planes.py``,
a whole workspace's in ``tenancy/account_lifecycle``.
"""
from __future__ import annotations

from shared.privacy.classification import DataClassification, RetentionClass, get_rules

# Days per retention class
RETENTION_DAYS: dict[RetentionClass, int] = {
    RetentionClass.EPHEMERAL: 0,      # Delete immediately after use
    RetentionClass.SHORT: 30,
    RetentionClass.STANDARD: 365,
    RetentionClass.EXTENDED: 1095,     # 3 years
    RetentionClass.COMPLIANCE: 2555,   # 7 years
    RetentionClass.PERMANENT: -1,      # Never
    RetentionClass.LEGAL_HOLD: -1,     # Until hold released
}


def get_retention_days(classification: DataClassification) -> int:
    """Get retention period in days for a classification tier."""
    rules = get_rules(classification)
    return RETENTION_DAYS.get(rules.retention, 365)

"""Semantic core (Semantic Spine 1 / U4): one fact shape and shared vocabularies.

See ``shared/semantic/fact.py`` for the models and ``shared/semantic/normalize.py``
for the SDK and provider interpreters. Vocabularies are generated from
``packages/shared/contracts/semantic-core-registry.json``.
"""

from shared.semantic.fact import (
    LEGACY_ENTITY_KIND_MAP,
    ProjectionStamp,
    SemanticActor,
    SemanticEntityRef,
    SemanticFact,
    SemanticProvenance,
    SemanticTime,
    SemanticValue,
    entity_ref_from,
    fact_id_for,
    stamp_projection,
)
from shared.semantic.normalize import (
    fact_from_provider_event,
    fact_from_sdk_event,
    qualified_provider_id,
)

__all__ = [
    "LEGACY_ENTITY_KIND_MAP",
    "ProjectionStamp",
    "SemanticActor",
    "SemanticEntityRef",
    "SemanticFact",
    "SemanticProvenance",
    "SemanticTime",
    "SemanticValue",
    "entity_ref_from",
    "fact_from_provider_event",
    "fact_from_sdk_event",
    "fact_id_for",
    "qualified_provider_id",
    "stamp_projection",
]

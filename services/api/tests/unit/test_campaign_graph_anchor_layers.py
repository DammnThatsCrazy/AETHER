"""The campaign graph never invents an interaction layer it has no evidence for."""
from __future__ import annotations

import pytest

from journeys.campaign.exploration import CampaignPopulationExplorer


class _Touchpoints:
    async def list_by_campaign(self, tenant_id, campaign_id, limit=100, **_):
        return [
            {"profile_id": "profile-aaaaaaaa", "channel": "paid_search", "touchpoint_type": "click"},
            {"profile_id": "profile-bbbbbbbb", "channel": "paid_social", "touchpoint_type": "view"},
        ]


def _explorer() -> CampaignPopulationExplorer:
    return CampaignPopulationExplorer(_Touchpoints(), None, None, None, None)


@pytest.mark.asyncio
async def test_observed_entity_edges_carry_no_interaction_layer():
    graph = await _explorer().get_graph_anchor("t-1", "campaign-1", request={"depth": 1})
    edges = [e for e in graph["edges"] if e["type"] == "CAMPAIGN_OBSERVED_ENTITY"]
    assert len(edges) == 2
    for edge in edges:
        assert edge["layer"] is None
        assert edge["structural"] is True
        assert "weight" not in edge


@pytest.mark.asyncio
async def test_layer_filter_excludes_structural_edges():
    # An A2A-only request must not receive campaign-observation edges, let
    # alone ones labelled H2H.
    graph = await _explorer().get_graph_anchor(
        "t-1", "campaign-1", request={"depth": 3, "relationship_layers": ["A2A"]}
    )
    assert graph["edges"] == []
    assert all(e.get("layer") != "H2H" for e in graph["edges"])

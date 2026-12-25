// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@aether-app/features/intelligence', () => ({
  useRecommendationLineage: () => ({ data: null, isLoading: false, error: new Error('down') }),
}));

import { LineageView, RecommendationLineagePanel } from '@aether-app/components/recommendation-lineage';
import { recommendationLineageSchema } from '@aether-app/features/intelligence/lineage-types';

const lineage = recommendationLineageSchema.parse({
  version: 'lineage/v1',
  recommendation_id: 'rec-1',
  layers: [],
  stages: [
    { stage_id: 'evidence_event:evt-pay', layer: 'observed_fact', claim: 'observed', record_type: 'evidence_event',
      record_id: 'evt-pay', at: '2026-12-16T04:00:00+00:00', summary: 'payment request at 04:00 UTC', derived_from: [] },
    { stage_id: 'location_fact:loc-1', layer: 'geographic_context', claim: 'resolved', record_type: 'location_fact',
      record_id: 'loc-1', summary: 'agent agent_execution_region', derived_from: ['evidence_event:evt-pay'] },
    { stage_id: 'evidence_profile_signal:sig', layer: 'behavioral_inference', claim: 'inferred',
      record_type: 'evidence_profile_signal', summary: 'the agent often executes overnight', derived_from: [] },
    { stage_id: 'recommendation:rec-1', layer: 'recommendation', claim: 'recommended', record_type: 'recommendation',
      summary: "Review the agent's overnight spending policy",
      derived_from: ['evidence_event:evt-pay', 'location_fact:loc-1', 'evidence_profile_signal:sig'] },
    { stage_id: 'action:act-2', layer: 'authorized_action', claim: 'planned', record_type: 'action',
      summary: 'policy_update', derived_from: ['decision:dec-2'] },
    { stage_id: 'outcome:out-2', layer: 'measured_outcome', claim: 'measured', record_type: 'outcome',
      summary: 'out_of_window_spend', derived_from: ['action:act-2'] },
  ],
  integrity: [{ code: 'outcome_on_unexecuted_action', stage_id: 'outcome:out-2', severity: 'violation' }],
  summary: { by_claim: {}, by_layer: {}, measured: true, consistent: false },
  completeness: { complete: false, truncated: { outcomes: true, decisions: false } },
});

describe('LineageView', () => {
  it('shows every layer in order with each stage keeping its own claim', () => {
    render(<LineageView lineage={lineage} />);
    const layers = screen.getAllByTestId(/^lineage-layer-/).map((el) => el.dataset.testid);
    expect(layers).toEqual([
      'lineage-layer-observed_fact', 'lineage-layer-resolved_context', 'lineage-layer-geographic_context',
      'lineage-layer-economic_outcome', 'lineage-layer-behavioral_inference', 'lineage-layer-recommendation',
      'lineage-layer-authorized_action', 'lineage-layer-measured_outcome',
    ]);
    const inference = screen.getByTestId('lineage-stage-evidence_profile_signal:sig');
    expect(within(inference).getByText('inferred')).toBeInTheDocument();
    expect(within(screen.getByTestId('lineage-stage-recommendation:rec-1')).getByText('from 3 stages')).toBeInTheDocument();
    expect(within(screen.getByTestId('lineage-layer-economic_outcome')).getByText('Nothing recorded in this layer.')).toBeInTheDocument();
  });

  it('names order breaks on their stage and says when the read was partial', () => {
    render(<LineageView lineage={lineage} />);
    expect(screen.getByText('1 order break')).toBeInTheDocument();
    expect(within(screen.getByTestId('lineage-stage-outcome:out-2'))
      .getByText('An outcome was measured on an action that never ran.')).toBeInTheDocument();
    expect(screen.getByText(/Partial lineage: only the first records of outcomes were read/)).toBeInTheDocument();
  });

  it('says the lineage is unavailable rather than showing an empty chain', () => {
    render(<RecommendationLineagePanel recommendationId="rec-1" />);
    expect(screen.getByText('Lineage unavailable.')).toBeInTheDocument();
    expect(screen.queryByTestId('recommendation-lineage')).toBeNull();
  });
});

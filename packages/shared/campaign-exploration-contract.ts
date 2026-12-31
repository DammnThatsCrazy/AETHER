// =============================================================================
// Aether SDK — Campaign 360 Exploration Contract
//
// Canonical types for the Campaign 360 drill-down surface.
// Both Kyber (operator) and Aether (tenant) bind to these types.
// Backend shapes responses at GET /v1/campaigns/{id}/overview and sub-routes.
// =============================================================================

import type { RelationshipLayer } from './graph-contract';

// ── Population funnel ─────────────────────────────────────────────────────────

/**
 * Exposure counts distinct subjects. Conversions count distinct events.
 * observed >= resolved >= engaged and converted >= attributed
 * 'incremental' is additionality-only (requires holdout/control)
 */
export type PopulationType =
  | 'observed'
  | 'resolved'
  | 'engaged'
  | 'converted'
  | 'attributed'
  | 'incremental';

// ── Time range ────────────────────────────────────────────────────────────────

export interface CampaignTimeRange {
  start: string; // ISO date string
  end: string;   // ISO date string
  tz?: string;   // IANA tz name, default UTC
}

// ── Exploration filter ────────────────────────────────────────────────────────

export interface CampaignExplorationFilter {
  campaign_id: string;
  time_range?: CampaignTimeRange;
  population?: PopulationType;
  attribution_model?: string;
  attribution_run_id?: string;
  channel?: string;
  cluster_id?: string;
  entity_type?: string;
  consent_state?: 'granted' | 'denied' | 'unknown';
  limit?: number;
  cursor?: string;
}

// ── Overview ──────────────────────────────────────────────────────────────────

export interface CampaignDataQuality {
  connector_freshness: 'unknown' | 'fresh' | 'stale' | 'missing';
  attribution_run_freshness: 'unavailable' | 'fresh' | 'stale' | 'missing';
  projection_lag_hours: number | null;
  reconciliation_status: 'unknown' | 'inconsistent' | 'ok' | 'warn' | 'error';
  completeness_pct: number | null;
}

export interface CampaignWalletMetrics {
  sessions: number;
  connected_wallets: number;
  active_wallets: number;
  converting_wallets: number;
  activation_rate: number | null;
  conversion_rate: number | null;
  cost_per_active_usd: string | null;
  cost_per_converting_usd: string | null;
  actions: number;
  cross_chain_actions: number;
  volume_usd: string | null;
  price_coverage: number | null;
  unpriced_count: number;
  unpriced_native: Record<string, string>;
}

export type CampaignActionKind = 'bridge' | 'transfer' | 'swap' | 'mint' | 'stake';

export type CampaignWalletReport =
  | { state: 'unavailable' | 'window_too_large' | 'unsupported_scope' | 'empty' }
  | (CampaignWalletMetrics & {
      state: 'available' | 'partial';
      basis: 'session_last_click';
      lookback_hours: number;
      excluded: Record<string, number>;
      unattributed_wallets: number;
      breakdown: Array<CampaignWalletMetrics & { chain: string; app: string }>;
      kinds: Array<CampaignWalletMetrics & { kind: CampaignActionKind }>;
      routes: Array<CampaignWalletMetrics & { source: string; destination: string; provider: string }>;
    });

export interface CampaignUnitTotal { unit: string; amount: string; transfers: number }

/** What the campaign's wallets did next. A sequence in time, never proof of cause. */
export type CampaignWalletFinance =
  | { state: 'unavailable' | 'window_too_large' | 'empty' }
  | {
      state: 'available' | 'partial';
      gaps: Array<'wallet_limit' | 'report_limit' | 'result_limit' | 'consent_missing' | 'wallet_not_linked'>;
      basis: 'after_first_verified_action';
      followup_days: number;
      execution_by_aether: false;
      wallets: { verified: number; consented: number; linked: number; with_later_activity: number };
      verified_actions: {
        total: number; by_kind: Partial<Record<CampaignActionKind, number>>; also_reported: number; different_amounts: number;
      };
      later: {
        reports: number; by_category: Record<string, number>; by_provider: Record<string, number>;
        paid: CampaignUnitTotal[]; received: CampaignUnitTotal[];
      };
      agents: Array<{ id: string; reports: number; funded: CampaignUnitTotal[] }>;
      reports: Array<{
        id: string; observed_at: string; provider: string; category: string; activity: string; stage: string;
        metrics: Record<string, string>; metric_units: Record<string, string>;
        participants: Array<{ role: string; kind: string; id: string }>;
      }>;
    };

export interface CampaignOverviewResponse {
  web3?: CampaignWalletReport;
  campaign_id: string;
  campaign_name: string;
  status: string;
  channel: string;
  period: CampaignTimeRange;

  // Spend
  spend_usd: number | null;
  impressions: number | null;
  clicks: number | null;
  cpm: number | null;
  cpc: number | null;
  ctr: number | null;

  // Population funnel counts
  observed_count: number;
  resolved_count: number;
  engaged_count: number;
  converted_count: number | null;
  attributed_count: number | null;

  // Conversion & revenue
  conversion_count: number | null;
  fractional_attributed_conversions: number | null;
  gross_attributed_revenue: number | null;
  net_attributed_revenue: number | null;
  roas: number | null;

  // Identity quality
  identity_resolution_rate: number | null;
  data_quality: CampaignDataQuality;

  spend_state: 'available' | 'partial' | 'unavailable';
  credit_state: 'available' | 'unavailable' | 'no_matching_run';
  credit_count: number | null;
  revenue_complete: boolean;
  unconverted_credit_count: number | null;
  weight_reconciliation: {
    runs: number; within_tolerance: number; unknown: number; tolerance: string;
    state: 'inconsistent' | 'unknown' | 'reconciled';
  } | null;
  measurement_context: {
    tenant_id: string; campaign_id: string; attribution_run_ids: string[]; hash: string;
    window_start: string; window_end: string; timezone: string; attribution_model: string; registry_version: string;
  };

  // Attribution context
  attribution_model: string;
  attribution_run_id: string | null;
  total_credit_weight: number | null;
  touchpoint_count: number | null;
}

// ── Population row ────────────────────────────────────────────────────────────

export interface CampaignPopulationRow {
  entity_id: string;
  entity_type: string;
  cluster_id: string | null;
  touchpoint_count: number;
  conversion_count: number | null;
  attributed_revenue: number | null;
  attribution_credit: number | null;
  identity_confidence: number | null;
  last_activity_at: string | null;
  channels: string[];
}

export interface CampaignPopulationResponse {
  campaign_id: string;
  population: PopulationType;
  items: CampaignPopulationRow[];
  pagination: {
    limit: number;
    next_cursor: string | null;
    has_more: boolean;
    total_count: number | null;
  };
}

// ── Cluster row ───────────────────────────────────────────────────────────────

export interface CampaignClusterRow {
  cluster_id: string;
  member_count: number;
  entity_type_counts: Record<string, number>;
  touchpoint_count: number;
  conversion_count: number;
  attributed_gross_revenue: number;
  attributed_net_revenue: number;
  top_channels: string[];
  identity_confidence: number | null;
}

export interface CampaignClustersResponse {
  campaign_id: string;
  items: CampaignClusterRow[];
  pagination: {
    limit: number;
    next_cursor: string | null;
    has_more: boolean;
  };
}

// ── Entity row ────────────────────────────────────────────────────────────────

export interface CampaignEntityRow {
  canonical_id: string;
  entity_type: string;
  cluster_id: string | null;
  display_name: string | null;
  touchpoint_count: number;
  conversion_count: number;
  attributed_revenue: number;
  last_activity_at: string | null;
}

export interface CampaignEntitiesResponse {
  campaign_id: string;
  items: CampaignEntityRow[];
  pagination: {
    limit: number;
    next_cursor: string | null;
    has_more: boolean;
  };
}

// ── Journey row ───────────────────────────────────────────────────────────────

export interface CampaignJourneyRow {
  journey_id: string;
  profile_id: string | null;
  cluster_id: string | null;
  stage_count: number;
  campaign_touchpoint_count: number;
  converted: boolean;
  gross_revenue: number;
  started_at: string | null;
  completed_at: string | null;
}

export interface CampaignJourneysResponse {
  campaign_id: string;
  items: CampaignJourneyRow[];
  pagination: {
    limit: number;
    next_cursor: string | null;
    has_more: boolean;
  };
}

// ── Conversion row ────────────────────────────────────────────────────────────

export interface CampaignConversionRow {
  conversion_id: string;
  profile_id: string | null;
  cluster_id: string | null;
  conversion_type: string;
  status: string;
  gross_value: number;
  net_value: number;
  occurred_at: string;
  attribution_credit: number | null;
  attributed_model: string | null;
}

export interface CampaignConversionsResponse {
  campaign_id: string;
  items: CampaignConversionRow[];
  pagination: {
    limit: number;
    next_cursor: string | null;
    has_more: boolean;
  };
}

// ── Touchpoint row ────────────────────────────────────────────────────────────

export interface CampaignTouchpointRow {
  touchpoint_id: string;
  channel: string;
  source: string;
  user_id: string | null;
  session_id: string | null;
  event_type: string;
  is_conversion: boolean;
  revenue_usd: number;
  occurred_at: string;
}

export interface CampaignTouchpointsResponse {
  campaign_id: string;
  items: CampaignTouchpointRow[];
  pagination: {
    limit: number;
    next_cursor: string | null;
    has_more: boolean;
  };
}

// ── Graph request & response ──────────────────────────────────────────────────

export interface CampaignGraphRequest {
  anchor: string; // campaign_id
  population?: PopulationType;
  time_range?: CampaignTimeRange;
  relationship_layers?: RelationshipLayer[];
  depth?: number; // max 3
  max_nodes?: number; // max 500
  max_edges?: number; // max 1500
  filters?: {
    entity_types?: string[];
    channels?: string[];
    cluster_id?: string;
    min_attribution_credit?: number;
  };
  continuation_token?: string;
}

export interface CampaignGraphNode {
  id: string;
  type: string; // VertexType value
  label: string;
  properties: Record<string, unknown>;
}

export interface CampaignGraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  layer: RelationshipLayer;
  weight?: number;
  properties?: Record<string, unknown>;
}

export interface CampaignGraphResponse {
  campaign_id: string;
  nodes: CampaignGraphNode[];
  edges: CampaignGraphEdge[];
  node_count: number;
  edge_count: number;
  truncated: boolean;
  truncation_reason: string | null;
  continuation_token: string | null;
  depth_reached: number;
  query_budget: {
    max_nodes: number;
    max_edges: number;
    max_depth: number;
    elapsed_ms: number;
  };
}

// ── Evidence envelope ─────────────────────────────────────────────────────────

export interface EvidenceEnvelope {
  tenant_id: string;
  canonical_id: string;
  source_record_ids: string[];
  attribution_run_id: string | null;
  model_name: string | null;
  model_version: string | null;
  computed_at: string | null;
  confidence: number | null; // 0–1
  consent_status: 'granted' | 'denied' | 'unknown';
  data_quality: {
    completeness: number | null; // 0–1
    freshness_hours: number | null;
    source_count: number;
  };
  provenance: Array<{
    source: string;
    record_id: string;
    ingested_at: string | null;
  }>;
}

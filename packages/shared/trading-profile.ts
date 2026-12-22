// =============================================================================
// Aether SDK — Trading Profile Types
// =============================================================================

import type { TimeWindow } from './asset-composition';

export type GasStrategy = 'fast' | 'normal' | 'slow';

export interface TradingPair {
  /** e.g. "ETH/USDC" */
  readonly pair: string;
  readonly trade_count: number;
  readonly volume_usd: number;
}

export interface ProtocolLoyalty {
  readonly protocol_name: string;
  readonly protocol_id?: string;
  /** Percentage of total volume transacted through this protocol */
  readonly volume_pct: number;
}

export interface TradingProfile {
  readonly entity_id: string;
  readonly window: TimeWindow;
  /** Top trading pairs by volume, sorted descending */
  readonly favorite_pairs: TradingPair[];
  /** Top-3 protocols by volume share */
  readonly protocol_loyalty: ProtocolLoyalty[];
  /** Gas price preference relative to network P50 */
  readonly gas_strategy: GasStrategy;
  /** Average slippage tolerance as a percentage */
  readonly avg_slippage_pct: number;
  readonly avg_trade_size_usd: number;
  /** Ratio of successful transactions */
  readonly tx_success_rate: number;
  /** Average gas cost in USD per transaction */
  readonly avg_gas_cost_usd: number;
  readonly computed_at: string;
}

// =============================================================================
// Trading observability (WO-18, ADR-015). Reported activity only: Aether
// observes trading that people and agents do elsewhere and never trades,
// signs or moves funds. Shapes follow services/api/identity/profile/trading.py
// and connectors/external_account_observability/trading_coverage.py.
// =============================================================================

export type TradingMode = 'backtest' | 'practice' | 'paper' | 'live' | 'unknown';
export type TradingMarketFamily = 'web3' | 'brokerage' | 'prediction_market';
/** `unavailable` means the read failed or is off, never "no trading". */
export type TradingReadState = 'available' | 'empty' | 'suppressed' | 'unavailable';
export type PlatformMatchStatus = 'known' | 'unknown' | 'ambiguous';
export type TradingRouteRole =
  | 'wallet_app' | 'aggregator' | 'venue' | 'pool' | 'protocol' | 'bridge' | 'broker'
  | 'launchpad' | 'reporting_source' | 'other';

export interface TradingPartyRef {
  readonly kind: 'human' | 'agent';
  readonly id: string;
}

export interface TradingPlatformRef {
  readonly platform_id: string;
  readonly display_name: string;
  readonly category?: string;
  readonly group?: string;
}

export interface TradingRouteStep {
  readonly order?: number;
  readonly role: TradingRouteRole;
  readonly status: PlatformMatchStatus;
  readonly key_type?: 'id' | 'hostname' | 'contract';
  readonly key?: string;
  readonly platform?: TradingPlatformRef | null;
  readonly sources?: readonly string[];
  readonly candidates?: readonly TradingPlatformRef[];
}

export interface TradingObservationView {
  readonly observation_id: string;
  readonly kind: string;
  readonly observed_at: string;
  readonly provider: string;
  readonly market_family: TradingMarketFamily;
  readonly mode: TradingMode;
  readonly operating_mode?: string | null;
  readonly roles: readonly ('actor' | 'owner' | 'principal')[];
  readonly actor: TradingPartyRef;
  readonly owner: TradingPartyRef;
  readonly principal: TradingPartyRef | null;
  readonly delegation_id?: string | null;
  readonly portfolio_id: string;
  readonly desk?: { readonly desk_id?: string; readonly role?: string } | null;
  readonly route: readonly TradingRouteStep[];
  readonly instrument?: string | null;
  readonly quote_asset?: string | null;
  readonly strategy_id?: string | null;
  readonly policy_id?: string | null;
  readonly policy_version?: string | null;
  readonly details: Readonly<Record<string, unknown>>;
  readonly consistency: {
    readonly status: 'consistent' | 'inconsistent' | 'not_applicable';
    readonly reasons?: readonly string[];
    readonly non_passing_gates?: readonly string[];
    /** Orders: what protected it, as reported (Aether never protects an order). */
    readonly protection?: 'broker_held' | 'intended_only' | 'none';
    /** Reviews naming a checklist (``seven_gate``): gates left out, gates waived by reduced sizing. */
    readonly checklist?: {
      readonly name: 'seven_gate';
      readonly missing_gates: readonly string[];
      readonly reduced_sizing_for: readonly string[];
      readonly sizing?: 'full' | 'reduced' | 'none' | null;
    };
  };
}

export interface TradingActivity {
  readonly state: TradingReadState;
  readonly reason?: string | null;
  readonly items: readonly TradingObservationView[];
  readonly shown?: number;
  readonly suppressed?: number;
  readonly truncated?: boolean;
  readonly note?: string;
}

export interface AgentTradingProfile {
  readonly state: TradingReadState;
  readonly reason?: string | null;
  readonly decisions: readonly TradingObservationView[];
  readonly strategies: readonly string[];
  readonly desk_roles: readonly string[];
  readonly principals: readonly TradingPartyRef[];
  readonly platforms: readonly (TradingPlatformRef & { readonly roles: readonly TradingRouteRole[] })[];
  readonly summary: {
    readonly by_kind: Readonly<Record<string, number>>;
    readonly by_mode: Readonly<Record<string, number>>;
    readonly inconsistent_reviews: number;
    readonly inconsistent_orders?: number;
    /** Reported order protection counts, per mode (never summed across modes). */
    readonly order_protection_by_mode?: Readonly<Record<string, Readonly<Record<string, number>>>>;
  };
  readonly shown?: number;
  readonly suppressed?: number;
  readonly truncated?: boolean;
}

/** A measured rate: always read the numerator and denominator, not only the rate. */
export interface CoverageRate {
  readonly numerator: number;
  readonly denominator: number;
  readonly rate: number | null;
}

export interface TradingSourceCoverage {
  readonly provider: string;
  readonly attempts: number;
  readonly accepted: number;
  readonly duplicates: CoverageRate;
  readonly conflicts: CoverageRate;
  readonly consent_denied: CoverageRate;
  readonly invalid: CoverageRate;
  readonly missing_actor_evidence: CoverageRate;
  readonly unknown_route_steps: CoverageRate;
  readonly ambiguous_route_steps: CoverageRate;
  readonly newest_observed_at: string | null;
  readonly data_age_seconds: number | null;
}

export interface TradingLabelFeedCoverage {
  readonly state: string | null;
  readonly rows: number | null;
  readonly published_at: string | null;
  readonly label_age_seconds: number | null;
  readonly last_refresh_at: string | null;
  readonly failed_pulls: CoverageRate;
}

export interface TradingCoverage {
  readonly window_days: number;
  readonly sources: readonly TradingSourceCoverage[];
  readonly label_feeds: {
    readonly tenant_dune?: TradingLabelFeedCoverage;
    readonly olympus_dune?: TradingLabelFeedCoverage;
    readonly tenant_registry?: Readonly<Record<string, unknown>> | null;
  };
  readonly note?: string;
}

export interface TradingPlatformLabel extends TradingPlatformRef {
  readonly source: 'registry' | 'tenant_registry' | 'tenant_dune' | 'olympus_dune';
  readonly aliases: readonly string[];
  readonly hostnames: readonly string[];
  readonly contracts: readonly { readonly chain_id: string; readonly contract_address: string }[];
}

export interface TradingLabelSourceState {
  readonly state: string;
  readonly rows?: number | null;
  readonly published_at?: string | null;
  readonly reason?: string | null;
}

export interface TradingPlatformSearch {
  readonly items: readonly TradingPlatformLabel[];
  readonly sources: Readonly<Record<string, TradingLabelSourceState>>;
  readonly registry?: Readonly<Record<string, unknown>>;
  readonly note?: string;
}

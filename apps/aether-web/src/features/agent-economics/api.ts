import { useRef, useState } from 'react';
import { useCapabilities, useQuery } from '@aether/ui';
import { useGraphContext } from '@aether/ui/exploration';
import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';

/** Agent economics (WO-17, EC-02 to EC-11): did a team of agents earn what it
 *  spent, and which records show it. Shapes follow
 *  services/api/intelligence/work_evidence/economics/. Amounts are whole
 *  numbers in the smallest unit, sent as text. Aether reads what the tenant's
 *  systems reported; it never pays, signs or blocks. */

const PREFIX = '/v1/work-evidence/economics';

/** Whole number in the smallest unit, as text. Never parse it into a float. */
const units = z.string().regex(/^-?\d+$/);
const coverage = z.enum(['covered', 'shortfall', 'unknown']);
const overall = z.enum(['covered_every_period', 'shortfall', 'unknown']);
export type Coverage = z.infer<typeof coverage> | z.infer<typeof overall>;

const freshness = z.object({ state: z.string(), since: z.string().nullable(), text: z.string().nullable(), periods: z.array(z.number()) }).passthrough();
export type Freshness = z.infer<typeof freshness>;

const frame = {
  freshness,
  window: z.object({ start: z.string(), end: z.string(), periods: z.number(), days: z.number(), unit: z.string(),
    decimals: z.number() }).passthrough(),
  as_of: z.string(),
  basis: z.string(),
  inputs_digest: z.string(),
};
const framed = <T extends z.ZodTypeAny>(result: T) => z.object({ ...frame, result }).passthrough();

const periodSchema = z.object({
  index: z.number(), start: z.string(), end: z.string(), coverage,
  independent: units, related: units, unknown: units, unproven: units, contract_income: units, refunded: units,
  seed: units, debt: units, subsidy: units, paid_by_others: units, outsourced: units, spend: units,
  independent_margin: units, without_largest_payer: units,
  costs: z.record(z.string(), units), gaps: z.array(z.string()), operations: z.array(z.string()),
}).passthrough();
export type Period = z.infer<typeof periodSchema>;

const overviewSchema = z.object({
  ...frame,
  freshness: freshness.and(z.object({ scopes: z.record(z.string(), freshness) })),
  projection: z.object({
    unit: z.string(), decimals: z.number(), digest: z.string(), gap_text: z.record(z.string(), z.string()),
    views: z.record(z.string(), z.object({ scope: z.string(), periods: z.array(periodSchema), independent_coverage: overall }).passthrough()),
    quarantined: z.array(z.object({ reason: z.string() }).passthrough()),
  }).passthrough(),
}).passthrough();
export type Overview = z.infer<typeof overviewSchema>;

const code = z.object({ code: z.string(), text: z.string() }).passthrough();
const lensBase = { scope: z.string(), unit: z.string(), decimals: z.number() };
const budgetRow = z.object({ mandate: z.string(), actor_ref: z.string().nullable().optional(), state: z.string(), asset: z.string(),
  decimals: z.number(), cap: units, remaining: units, usable: units.nullable(), reasons: z.array(code) }).passthrough();
const nullableDay = z.string().nullable();
const earnedSchema = z.object({
  earned: units, costs: units, ratio: z.string().nullable(), text: z.string(),
  checklist: z.object({ title: z.string(), state: z.string(), note: z.string(),
    checks: z.array(z.object({ code: z.string(), text: z.string(), state: z.string() }).passthrough()) }).passthrough(),
  first_earned_purchase: z.array(z.object({ mandate: z.string(), earned: z.string(), earned_at: z.string(),
    bought: z.string().nullable(), bought_at: nullableDay, text: z.string() }).passthrough()),
}).passthrough();
const operatorSchema = framed(z.object({
  ...lensBase, earned: earnedSchema,
  headline: z.object({ state: z.string(), text: z.string(), gaps: z.array(code) }),
  who_paid: z.array(z.object({ payer: z.string(), relation: z.string(), source: z.string(), net: units, refunded: units,
    claimed: units }).passthrough()),
  dependence: z.object({ largest_payer: z.string().nullable(), net: units.nullable(), independent_total: units,
    periods: z.array(z.object({ index: z.number(), margin_without: units }).passthrough()) }).passthrough(),
  budget: z.object({ state: z.string(), text: z.string(), budget: budgetRow.nullable() }).passthrough(),
  hire_loops: z.array(z.unknown()),
}).passthrough());
export type OperatorLens = z.infer<typeof operatorSchema>['result'];
export type Earned = z.infer<typeof earnedSchema>;

const sellerSchema = framed(z.object({
  ...lensBase,
  orders: z.array(z.object({ order: z.string(), buyer: z.string(), state: z.string(), text: z.string(), net: units.nullable(),
    ordered_units: units.nullable(), delivered_units: units.nullable(), inside_scope: z.boolean(), operations: z.array(z.string()) }).passthrough()),
  totals: z.record(z.string(), z.object({ orders: z.number(), net: units.nullable() }).passthrough()),
  repeat_customers: z.array(z.object({ payer: z.string(), orders: z.array(z.string()), net: units }).passthrough()),
  shared_payers: z.array(z.object({ payer: z.string(), buyers: z.array(z.string()), known: z.array(z.string()),
    not_known: z.array(z.string()), text: z.string() }).passthrough()),
  no_order: z.object({ collected: units, payments: z.array(z.unknown()) }),
}).passthrough());
export type SellerLens = z.infer<typeof sellerSchema>['result'];

const spendRow = z.object({ spend: units, claimed: units, operations: z.array(z.string()) }).passthrough();
const buyerSchema = framed(z.object({
  ...lensBase,
  spend: units,
  by_task: z.array(spendRow.and(z.object({ task: z.string().nullable() }))),
  by_mandate: z.array(spendRow.and(z.object({ mandate: z.string().nullable() }))),
  by_supplier: z.array(spendRow.and(z.object({ supplier: z.string().nullable() }))),
  by_project: z.array(spendRow.and(z.object({ project: z.string().nullable() }))),
  by_deployment: z.array(spendRow.and(z.object({ deployment: z.string().nullable() }))),
  by_budget: z.array(spendRow.and(z.object({ budget: z.string().nullable() }))),
  charged_twice: z.array(z.unknown()), no_order_or_task: z.array(z.unknown()), authority: z.array(z.unknown()),
  after_authority_ended: z.array(z.unknown()), settled_late: z.array(z.unknown()),
}).passthrough());
export type BuyerLens = z.infer<typeof buyerSchema>['result'];

const platformSchema = framed(z.object({
  ...lensBase,
  sources: z.array(z.object({ source_system: z.string(), permissions: z.number(), accounts: z.number(), payments: z.number(),
    decisions: z.number(), only_claimed: z.number(), last_seen: nullableDay, recent: z.boolean().nullable() }).passthrough()),
  permissions: z.array(z.object({ mandate: z.string(), policy_version: z.string().nullable(), has_limit: z.boolean(),
    breaches: z.number(), ended_at: nullableDay, slowest_close_minutes: z.number().nullable(), text: z.string(),
    still_open: z.array(z.object({ account_ref: z.string() }).passthrough()) }).passthrough()),
  totals: z.object({ permissions: z.number(), with_a_rule_version: z.number(), with_a_limit: z.number(), ended: z.number(),
    ended_and_still_open_elsewhere: z.number() }),
}).passthrough());
export type PlatformLens = z.infer<typeof platformSchema>['result'];

const explainSchema = framed(z.object({
  operation: z.string(), kind: z.string(), stage: z.string(), at: z.string(), mandate: z.string(),
  money: z.object({ amount: units, asset: z.string(), decimals: z.number() }),
  steps: z.array(z.object({ step: z.string(), state: z.string(), text: z.string(), refs: z.array(z.string()) }).passthrough()),
  counts_as: z.array(z.object({ as: z.string(), text: z.string(), scopes: z.array(z.string()) }).passthrough()),
  missing: z.array(z.unknown()),
  who_chose: z.object({ question: z.string(), state: z.string(), text: z.string(), approval: z.string().nullable(),
    approver_ref: z.string().nullable(), run_ref: z.string().nullable(), policy_version: z.string().nullable() }).passthrough(),
  who_acted: z.object({ result: z.string(), actor_ref: z.string().nullable(), authority: z.string(),
    permitted_statement: z.string(), still_unknown: z.string().nullable() }).passthrough(),
}).passthrough());
export type Explained = z.infer<typeof explainSchema>['result'];

const asksSchema = z.object({
  ...frame,
  asks: z.array(z.object({
    id: z.string(), kind: z.string(), ask: z.string(), start: z.string().nullable(), end: z.string().nullable(),
    payer: z.string().nullable(), mandate: z.string().nullable(), operation: z.string().nullable(),
    amount_at_stake: z.object({ amount: units, asset: z.string(), decimals: z.number() }).passthrough().nullable(),
    settles: z.array(z.object({ answer: z.string(), text: z.string(), becomes: z.string() }).passthrough()),
    who_can_supply: z.string(),
  }).passthrough()),
}).passthrough();

const stressSchema = framed(z.object({
  ...lensBase, label: z.string(), rounding: z.string(), changes: z.array(z.string()),
  before: z.object({ periods: z.array(periodSchema), independent_coverage: overall }),
  after: z.object({ periods: z.array(periodSchema), independent_coverage: overall }),
  break_points: z.array(z.object({ index: z.number(), receipts_drop_percent: z.number().nullable(),
    cost_rise_percent: z.number().nullable(), reason: z.string().nullable() }).passthrough()),
}).passthrough());
export type Stressed = z.infer<typeof stressSchema>['result'];
export type Shock =
  | { kind: 'lose_payer'; payer: string }
  | { kind: 'sponsor_leaves' }
  | { kind: 'cost_change'; category: string; percent: number }
  | { kind: 'receipts_change' | 'supplier_change'; percent: number };

const side = z.object({ state: z.string(), independent: units, spend: units, margin: units, gaps: z.array(z.string()) }).passthrough();
const compareSchema = framed(z.object({
  then: z.string(), changed: z.boolean(), coverage_then: overall.nullable(), coverage_now: overall.nullable(),
  periods: z.array(z.object({ index: z.number(), start: z.string(), end: z.string(), then: side.nullable(), now: side.nullable(),
    changed: z.array(z.string()) }).passthrough()),
  because: z.array(z.object({ kind: z.string(), record_id: z.string(), recorded_at: z.string(), change: z.string(),
    correction_reason: z.string().nullable() }).passthrough()),
  not_tested: z.number(), withdrawn: z.number(),
}).passthrough());
export type Compared = z.infer<typeof compareSchema>['result'];

const ordersSchema = framed(z.object({
  tree: z.object({ unit: z.string(), decimals: z.number(), roots: z.array(z.string()),
    orders: z.array(z.object({ order_id: z.string(), buyer: z.string(), supplier: z.string(), depth: z.number(),
      net: units.nullable(), acceptance: z.string(), delivered_at: z.string().nullable() }).passthrough()) }).passthrough(),
  findings: z.array(z.object({ code: z.string(), subject: z.string(), text: z.string() }).passthrough()),
}).passthrough());

const rule = z.object({ amount: units, asset: z.string(), decimals: z.number() }).passthrough().nullable();
const pace = z.object({ state: z.string(), days_left: z.number().nullable() }).passthrough();
const moneySchema = framed(z.object({
  limits: z.array(z.object({
    mandate: z.string(), policy_version: z.string().nullable(), cap: rule, per_purchase: rule, per_period: rule,
    period_days: z.number().nullable(), allowed_payees: z.array(z.string()).nullable(),
    allowed_networks: z.array(z.string()).nullable(), checked: z.number(), unchecked: z.record(z.string(), z.number()), note: z.string().nullable(),
    breaches: z.array(z.object({ rule: z.string(), text: z.string(), operation: z.string(), at: z.string() }).passthrough()),
  }).passthrough()),
  budgets: z.array(budgetRow),
  liquidity: z.array(z.object({ account_ref: z.string(), asset: z.string(), decimals: z.number(), total: units.nullable(),
    spendable: units.nullable(), age_days: z.number().nullable(), reasons: z.array(code) }).passthrough()),
  runway: z.array(z.object({ kind: z.string(), asset: z.string(), credit_pool: z.string().nullable(), decimals: z.number(),
    left: units.nullable(), state: z.string(), days_left: z.number().nullable(), label: z.string(), reasons: z.array(code),
    without_largest_payer: pace.nullish(), dearer_compute: pace.nullish() }).passthrough()),
  credit_pools: z.array(z.object({ credit_pool: z.string(), asset: z.string(), decimals: z.number(), state: z.string(),
    bought: units, used: units, unused: units.nullable() }).passthrough()),
  bills: z.object({ state: z.string(), reasons: z.array(code) }).passthrough(),
}).passthrough());

const spentSide = z.object({ days: z.number(), purchases: z.number(), amount: units }).passthrough();
const accountsSchema = framed(z.object({
  moves: z.array(z.object({
    record_id: z.string(), actor_ref: z.string(), what: z.string(), before: z.string(), after: z.string(), at: z.string(), text: z.string(),
    spend_before: spentSide, spend_after: spentSide, new_payees: z.array(z.string()), payees_no_longer_used: z.array(z.string()),
    permissions_still_open: z.array(z.string()), note: z.string(),
  }).passthrough()),
  accounts: z.array(z.object({ account_ref: z.string(), network: z.string().nullable(), actors: z.array(z.string()),
    shared: z.boolean(), statement: z.string(),
    questions: z.record(z.string(), z.object({ question: z.string(), state: z.string(), text: z.string().nullable(),
      answers: z.array(z.object({ actor_ref: z.string() }).passthrough()) }).passthrough()) }).passthrough()),
  changes: z.array(z.object({ at: z.string(), label: z.string(), account_ref: z.string(), role: z.string(),
    actor_ref: z.string().nullable() }).passthrough()),
  routes: z.array(z.object({ operation: z.string(), state: z.string(), text: z.string() }).passthrough()),
}).passthrough());

const review = z.object({ state: z.string(), opened_at: z.string(), opened_by: z.string().nullable(), closed_at: z.string().nullable(),
  case_id: z.string().nullable(), text: z.string() }).passthrough().nullable();
const signalsSchema = z.object({
  ...frame,
  outcomes: z.record(z.string(), z.string()),
  settled: z.array(z.object({ signal_id: z.string(), kind: z.string(), operation: z.string().nullable(), order: z.string().nullable(),
    mandate: z.string().nullable(), case: review }).passthrough()),
  signals: z.array(z.object({ signal_id: z.string(), case: review, kind: z.string(), state: z.string(), title: z.string(), summary: z.string(), review: z.string(),
    operation: z.string().nullable(), first_seen: z.string(), missing: z.array(z.string()) }).passthrough()),
}).passthrough();

export type Review = z.infer<typeof review>;

const said = z.object({ method: z.string(), answer: z.string().nullable(), amount: units.nullable(), result: z.string() }).passthrough();
const methodsSchema = framed(z.object({
  unit: z.string(), decimals: z.number(),
  forecast: z.object({ state: z.string(), text: z.string(), start: z.string().optional(), end: z.string().optional(),
    happened: z.string().optional(), methods: z.array(said) }).passthrough(),
  actors: z.object({ operations: z.number(), named: z.record(z.string(), z.number()), on_a_shared_account: z.number() }),
}).passthrough());

const minimumSchema = framed(z.object({
  answers: z.number(), not_needed: z.array(z.string()),
  groups: z.array(z.object({ group: z.string(), label: z.string(), in_use: z.boolean(), kept: z.number(), lost: z.number(), wrong: z.number() })),
  with_tokens: z.object({ kept: z.number() }).passthrough(),
  deletion: z.object({ withdrawn: z.number(), still_holding_content: z.number(), same_as_never_sent: z.boolean() }),
}).passthrough());

const countsSchema = framed(z.object({
  registry: z.object({ listed: z.number(), answered: z.number().nullable(), answered_reason: z.string(), finished_a_paid_job: z.number(),
    had_a_repeat_buyer: z.number() }),
  jobs_per_payment: z.object({ payments: z.number(), jobs: z.number(), most_jobs_on_one_payment: z.number(),
    payments_for_several_jobs: z.number() }),
  accepted_without_an_address: z.object({ count: z.number(), of: z.number() }),
  days_to_reconcile: z.object({ orders: z.number(), median: z.number().nullable(), longest: z.number().nullable() }),
}));

const jobsSchema = framed(z.object({
  unit: z.string(), decimals: z.number(),
  jobs: z.array(z.object({ scope: z.string(), organization: z.string(), independent_coverage: overall,
    periods: z.array(periodSchema) }).passthrough()),
}).passthrough());

const linesSchema = framed(z.object({
  orders: z.array(z.string()),
  lines: z.array(z.object({ operation: z.string(), kind: z.string(), stage: z.string(), at: z.string(), amount: units,
    asset: z.string(), decimals: z.number(), verification: z.string() }).passthrough()),
}).passthrough());

const referenceSchema = z.object({
  samples: z.array(z.object({ id: z.string(), title: z.string() })),
  standards: z.object({
    layers: z.record(z.string(), z.string()),
    traps: z.array(z.object({ id: z.string(), text: z.string() }).passthrough()),
    entries: z.array(z.object({ id: z.string(), name: z.string(), layer: z.string(), status: z.string(),
      can_show: z.array(z.string()), cannot_show: z.array(z.string()) }).passthrough()),
  }).passthrough(),
}).passthrough();

const finding = z.object({ state: z.string(), text: z.string() });
const sharedWalletSchema = z.object({
  evidence: z.record(z.string(), z.boolean()), identity: finding, authority: finding, execution: finding, settlement: finding,
  delivery: finding, decision: z.string(),
  amount: z.object({ gross: units, refund: units, net: units, asset: z.string(), decimals: z.number() }).passthrough().nullable(),
}).passthrough();
const crossChainSchema = z.object({ status: z.string(), state: z.string(), payout: z.string(), finding: z.string(),
  follow_up: z.string(), merchant_paid: z.boolean().nullable() }).passthrough();
const casebookSchema = z.object({
  shared_wallet: z.object({ title: z.string(), text: z.string(),
    toggles: z.array(z.object({ id: z.string(), label: z.string(), default: z.boolean() })) }).passthrough(),
  cross_chain: z.object({ title: z.string(), text: z.string(), statuses: z.array(z.string()), default: z.string() }).passthrough(),
});

const snapshotSchema = z.object({ snapshot_id: z.string(), state: z.string(), kept_at: z.string(), digest: z.string().nullable() }).passthrough();
const checkedSchema = snapshotSchema.and(z.object({ check: z.object({ state: z.string(),
  why: z.array(z.object({ code: z.string(), count: z.number(), text: z.string() })) }).passthrough() }));
const signedSchema = z.object({ disclosure_id: z.string(), summary: z.record(z.string(), z.unknown()),
  signature: z.object({ alg: z.string(), key_id: z.string(), value: z.string() }) }).passthrough();

const tallySchema = z.record(z.string(), z.number());
const broughtSchema = z.object({
  records: z.number(), restated: z.number(), doubted: z.number(), by_kind: tallySchema, dry_run: z.boolean(), organization: z.string(), outcomes: tallySchema,
  skipped: z.array(z.object({ source: z.string(), reason: z.string(), count: z.number(), text: z.string() }).passthrough()),
}).passthrough();
export type Brought = z.infer<typeof broughtSchema>;
const fileSchema = z.object({ kind: z.string(), rows: z.number(), dry_run: z.boolean(), outcomes: tallySchema,
  errors: z.array(z.object({ row: z.number(), error: z.string() })) }).passthrough();
export type FileRead = z.infer<typeof fileSchema>;

/** What every read shares: which records, and as they were known when. */
export interface Reading {
  /** A synthetic scenario to read in place of the tenant's records. */
  readonly sample: string | null;
  /** Read the records as they were known at this time. */
  readonly knownAt: string | null;
}

function windowOf(reading: Reading): Record<string, string> {
  return { ...(reading.sample ? { sample: reading.sample } : {}), ...(reading.knownAt ? { known_at: reading.knownAt } : {}) };
}

const REFUSED: Record<string, string> = {
  code_not_usable: 'This code does not work. It may have been used, ended or be more than a week old. Ask them for a new one.',
  share_not_open: 'These orders are not open to you right now.',
  share_changed: 'It changed while you were looking. Read it again.',
  order_not_found: 'One of the orders is no longer in your records.',
};
const plain = (e: unknown): string => (e instanceof RestClientError && e.code && REFUSED[e.code]) || (e instanceof Error ? e.message : String(e));

/** True when agent economics is on and this tenant is on its list. */
export function useAgentEconomicsEnabled(): boolean {
  try {
    const { capabilities } = useCapabilities();
    return Boolean(capabilities?.feature_flags?.['agent_economics_enabled']);
  } catch {
    return false;
  }
}

function useRead<S extends z.ZodTypeAny>(path: string, schema: S, params: Record<string, string> = {}, ready = true) {
  const { scope } = useGraphContext();
  const query = new URLSearchParams(params).toString();
  const url = `${PREFIX}${path}${query ? `?${query}` : ''}`;
  const enabled = useAgentEconomicsEnabled() && ready;
  return useQuery<z.infer<S>>({ key: `agent-economics:${scope.tenant_id}:${url}`, fetcher: () => restClient.get(url, schema as z.ZodType<z.infer<S>>).catch((e: unknown) => { throw new Error(plain(e)); }), enabled });
}

export const useReference = () => useRead('/reference', referenceSchema);
export const useOverview = (r: Reading) => useRead('/overview', overviewSchema, windowOf(r));
export const useOperatorLens = (r: Reading, scope: string, on: boolean) =>
  useRead('/lenses/operator', operatorSchema, { ...windowOf(r), scope }, on);
export const useSellerLens = (r: Reading, scope: string, on: boolean) =>
  useRead('/lenses/seller', sellerSchema, { ...windowOf(r), scope }, on);
export const useBuyerLens = (r: Reading, scope: string, on: boolean) =>
  useRead('/lenses/buyer', buyerSchema, { ...windowOf(r), scope }, on);
export const usePlatformLens = (r: Reading, scope: string, on: boolean) =>
  useRead('/lenses/platform', platformSchema, { ...windowOf(r), scope }, on);
export const useCounts = (r: Reading) => useRead('/counts', countsSchema, windowOf(r));
export const useExplained = (r: Reading, operation: string | null) =>
  useRead('/explain', explainSchema, { ...windowOf(r), operation: operation ?? '' }, Boolean(operation));
export const useNextEvidence = (r: Reading, scope: string) =>
  useRead('/next-evidence', asksSchema, { ...windowOf(r), scope }, Boolean(scope));
export const useCompared = (r: Reading, scope: string, then: string | null) =>
  useRead('/compare', compareSchema, { ...windowOf(r), scope, then: then ?? '' }, Boolean(then && scope));
export const useOrders = (r: Reading) => useRead('/orders', ordersSchema, windowOf(r));
export const useMoney = (r: Reading) => useRead('/money', moneySchema, windowOf(r));
export const useAccounts = (r: Reading) => useRead('/accounts', accountsSchema, windowOf(r));
export const useSignals = (r: Reading) => useRead('/signals', signalsSchema, windowOf(r));
export const useMethods = (r: Reading, scope: string) => useRead('/methods', methodsSchema, { ...windowOf(r), scope }, Boolean(scope));
export const useMinimumData = (r: Reading) => useRead('/minimum-data', minimumSchema, windowOf(r));
export const useAgentJobs = (agentRef: string) =>
  useRead(`/agents/${encodeURIComponent(agentRef)}`, jobsSchema, {}, Boolean(agentRef));
export const useTaskLines = (taskRef: string | null) =>
  useRead(`/tasks/${encodeURIComponent(taskRef ?? '')}`, linesSchema, {}, Boolean(taskRef));
export const useCaseLines = (caseId: string) =>
  useRead(`/cases/${encodeURIComponent(caseId)}`, linesSchema, {}, Boolean(caseId));
export const useCasebook = () => useRead('/casebook', casebookSchema);
export const useCrossChain = (status: string | null) =>
  useRead('/casebook/cross-chain', crossChainSchema, { status: status ?? '' }, Boolean(status));
export const useSnapshots = () => useRead('/snapshots', z.object({ snapshots: z.array(snapshotSchema) }));

export function useSharedWallet(have: readonly string[] | null) {
  // Repeated `have` keys, in a fixed order so the same choice is one cached answer.
  const query = [...(have ?? [])].sort().map(h => `have=${encodeURIComponent(h)}`).join('&');
  return useRead(`/casebook/shared-wallet${query ? `?${query}` : ''}`, sharedWalletSchema, {}, have !== null);
}

/** Marks a request, so that its answer can be dropped when something newer has replaced it. */
export function useLatest() {
  const last = useRef(0);
  return () => {
    const mine = ++last.current;
    return () => mine === last.current;
  };
}

export function useAction<A extends unknown[], T>(run: (...args: A) => Promise<T>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const call = async (...args: A): Promise<T | null> => {
    setBusy(true);
    setError(null);
    try {
      return await run(...args);
    } catch (e) {
      setError(plain(e));
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { call, busy, error };
}

export const useStress = () => useAction((r: Reading, scope: string, shocks: readonly Shock[]) =>
  restClient.post(`${PREFIX}/stress`, stressSchema, { ...windowOf(r), scope, shocks }));

/** Both only show what would happen until `dryRun` is false. */
export const useBringIn = () => useAction((organization: string, dryRun: boolean) =>
  restClient.post(`${PREFIX}/intake`, broughtSchema, { organization, dry_run: dryRun }));
export const useReadFile = () => useAction((kind: string, text: string, dryRun: boolean, reason: string) =>
  restClient.post(`${PREFIX}/records/csv`, fileSchema, { kind, text, dry_run: dryRun, ...(reason ? { correction_reason: reason } : {}) }));

export const useKeepResult = () => useAction((scope: string | null) =>
  restClient.post(`${PREFIX}/snapshots`, snapshotSchema, scope ? { scope } : {}));

const reviewedSchema = z.object({ signal_id: z.string(), state: z.string() }).passthrough();
export const useOpenReview = () => useAction((id: string) => restClient.post(`${PREFIX}/reviews`, reviewedSchema, { signal_id: id }));
export const useCloseReview = () => useAction((id: string, outcome: string) =>
  restClient.post(`${PREFIX}/reviews/close`, reviewedSchema, { signal_id: id, outcome }));

const assets = z.array(z.object({ asset: z.string(), decimals: z.number(), amount: units }));
const shareSide = z.object({
  role: z.string(), ordered_at: z.string().nullable(), due_at: z.string().nullable(), delivered_at: z.string().nullable(),
  acceptance: z.string(), delivered_units: z.union([z.number(), z.string()]).nullable(), verification: z.string(),
  paid: assets.nullable(), claimed: assets, billed: assets,
}).passthrough();
const shareSchema = z.object({
  share_id: z.string(), state: z.string(), text: z.string(), their_name: z.string().nullable(), own_name: z.string(), purpose: z.string(),
  until: z.string(), opened_at: z.string(), orders: z.array(z.object({ reference: z.string(), order: z.string() })),
}).passthrough();
const sharedSchema = shareSchema.and(z.object({
  as_of: z.string(), only_you: z.array(z.string()),
  found: z.array(z.object({ reference: z.string(), yours: shareSide.nullable(), theirs: shareSide.nullable(),
    checks: z.array(z.object({ what: z.string(), label: z.string(), state: z.string() })) })),
}));
const offerSchema = z.object({ their_name: z.string(), purpose: z.string(), until: z.string(), references: z.array(z.string()) });
const movedSchema = z.object({ share_id: z.string(), state: z.string() });
export type Share = z.infer<typeof shareSchema>;
export type ShareSide = z.infer<typeof shareSide>;
export type Offer = z.infer<typeof offerSchema>;

export const useShares = () => useRead('/shares', z.object({ shares: z.array(shareSchema) }));
export const useSharedOrders = (id: string) => useRead(`/shares/${encodeURIComponent(id)}`, sharedSchema);
export const useOffer = () => useAction((body: { own_name: string; purpose: string; until: string; orders: Record<string, string> }) =>
  restClient.post(`${PREFIX}/shares`, z.object({ share_id: z.string(), code: z.string(), code_until: z.string() }), body));
export const useReadOffer = () => useAction((offered: string) => restClient.post(`${PREFIX}/shares/read`, offerSchema, { code: offered }));
export const useAnswer = () => useAction((offered: string, own_name: string, orders: Record<string, string>) =>
  restClient.post(`${PREFIX}/shares/answer`, movedSchema, { code: offered, own_name, orders }));
export const useMoveShare = () => useAction((id: string, to: 'confirm' | 'end') =>
  restClient.post(`${PREFIX}/shares/${to}`, movedSchema, { share_id: id }));

export const useCheckResult = () => useAction((id: string) =>
  restClient.get(`${PREFIX}/snapshots/${encodeURIComponent(id)}`, checkedSchema));

function saveFile(name: string, type: string, body: string): void {
  const url = URL.createObjectURL(new Blob([body], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export const useSignExport = () => useAction(async (r: Reading, scope: string, audience: string, purpose: string) => {
  const signed = await restClient.post(`${PREFIX}/export/signed`, signedSchema, { ...windowOf(r), scope, audience, purpose });
  saveFile(`agent-economics-${signed.disclosure_id}.json`, 'application/json', JSON.stringify(signed, null, 2));
  return signed;
});

export const useDownload = () => useAction(async (r: Reading, format: 'json' | 'csv') => {
  const query = new URLSearchParams(windowOf(r)).toString();
  const suffix = query ? `?${query}` : '';
  if (format === 'csv') {
    saveFile('agent-economics.csv', 'text/csv',
      await restClient.get(`${PREFIX}/export.csv${suffix}`, z.string(), { responseType: 'text' }));
  } else {
    saveFile('agent-economics.json', 'application/json',
      JSON.stringify(await restClient.get(`${PREFIX}/export${suffix}`, z.unknown()), null, 2));
  }
  return true;
});

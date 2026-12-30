import type { CampaignWalletReport } from '@olympuslabs/aether-shared/campaign-exploration-contract';
import { Card, CardContent, CardHeader, CardTitle, LoadingState, ErrorState, Badge, formatCampaignUSD, formatCount, formatDecimal, useTimeContext, type TimeContext } from '@aether/ui';
import type { Campaign360OverviewParams } from '../use-campaign-360';
import { useCampaign360Overview } from '../use-campaign-360';

function Metric({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <Card>
      <CardContent className="pt-4">
        <div className="text-xs text-text-muted font-mono">{label}</div>
        <div className="mt-1 text-2xl font-semibold">{value}</div>
      </CardContent>
    </Card>
  );
}

function fmtUSD(n: number, ctx: TimeContext) {
  return `$${formatDecimal(n, ctx, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function fmtPct(n: number | null) {
  if (n == null) return '—';
  return `${(n * 100).toFixed(1)}%`;
}

interface Props {
  params: Campaign360OverviewParams;
}

export function Campaign360Overview({ params }: Props) {
  const { data, loading, error } = useCampaign360Overview(params);
  const timeCtx = useTimeContext();

  if (loading) return <LoadingState lines={6} className="p-4" />;
  if (error) return <ErrorState title="Overview unavailable" message={error} />;
  if (!data) return null;

  const d = data as Record<string, unknown>;
  const web3 = d.web3 as CampaignWalletReport | undefined;
  const qualityStatus = (d.data_quality as Record<string, unknown>)?.reconciliation_status;

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <span className="text-sm text-text-secondary">Attribution model:</span>
        <Badge variant="default">{String(d.attribution_model ?? 'last_touch')}</Badge>
        {qualityStatus === 'ok' && <Badge variant="success">Reconciled</Badge>}
        {qualityStatus === 'warn' && <Badge variant="warning">Reconciliation warning</Badge>}
        {qualityStatus === 'error' && <Badge variant="danger">Reconciliation error</Badge>}
      </div>

      <div className="grid gap-4 md:grid-cols-3 lg:grid-cols-5">
        <Metric label="Spend" value={fmtUSD(Number(d.spend_usd ?? 0), timeCtx)} />
        <Metric label="Impressions" value={formatCount(Number(d.impressions ?? 0), timeCtx)} />
        <Metric label="Clicks" value={formatCount(Number(d.clicks ?? 0), timeCtx)} />
        <Metric label="CTR" value={fmtPct(d.ctr as number | null)} />
        <Metric label="CPC" value={d.cpc != null ? fmtUSD(Number(d.cpc), timeCtx) : '—'} />
      </div>

      {web3 && (
        <section aria-label="Web3 campaign reporting">
          <h3 className="text-sm font-medium text-text-secondary mb-2">Web3 · {web3.state.replace(/_/g, ' ')}</h3>
          {'actions' in web3 && <>
            <div className="grid gap-4 md:grid-cols-4">
              <Metric label="Active wallets" value={formatCount(web3.active_wallets, timeCtx)} />
              <Metric label="Cross-chain actions" value={formatCount(web3.cross_chain_actions, timeCtx)} />
              <Metric label="Priced volume" value={formatCampaignUSD(web3.volume_usd)} />
              <Metric label="Price coverage" value={fmtPct(web3.price_coverage)} />
            </div>
            <p className="mt-2 text-xs text-text-secondary">
              Last session click · {web3.unpriced_count} unpriced · {web3.unattributed_wallets} unresolved wallets
              {Object.entries(web3.excluded).map(([reason, n]) => <span key={reason}> · {n} {reason.replace(/_/g, ' ')}</span>)}
            </p>
          </>}
        </section>
      )}

      <div>
        <h3 className="text-sm font-medium text-text-secondary mb-2">Population funnel</h3>
        <div className="grid gap-4 md:grid-cols-5">
          {[
            { label: 'Observed', value: Number(d.observed_count ?? 0), color: 'bg-blue-500' },
            { label: 'Resolved', value: Number(d.resolved_count ?? 0), color: 'bg-indigo-500' },
            { label: 'Engaged', value: Number(d.engaged_count ?? 0), color: 'bg-violet-500' },
            { label: 'Converted', value: Number(d.converted_count ?? 0), color: 'bg-purple-500' },
            { label: 'Attributed', value: Number(d.attributed_count ?? 0), color: 'bg-pink-500' },
          ].map(({ label, value, color }) => (
            <Card key={label}>
              <CardContent className="pt-4">
                <div className="flex items-center gap-2 mb-1">
                  <div className={`w-2 h-2 rounded-full ${color}`} />
                  <div className="text-xs text-text-muted font-mono">{label}</div>
                </div>
                <div className="text-xl font-semibold">{formatCount(value, timeCtx)}</div>
              </CardContent>
            </Card>
          ))}
        </div>
      </div>

      <div>
        <h3 className="text-sm font-medium text-text-secondary mb-2">Attribution economics</h3>
        <div className="grid gap-4 md:grid-cols-3">
          <Metric label="Gross attributed revenue" value={fmtUSD(Number(d.gross_attributed_revenue ?? 0), timeCtx)} />
          <Metric label="Net attributed revenue" value={fmtUSD(Number(d.net_attributed_revenue ?? 0), timeCtx)} />
          <Metric label="ROAS" value={d.roas != null ? `${Number(d.roas).toFixed(2)}x` : '—'} />
        </div>
      </div>

      <div>
        <h3 className="text-sm font-medium text-text-secondary mb-2">Identity quality</h3>
        <div className="grid gap-4 md:grid-cols-3">
          <Metric label="Resolution rate" value={fmtPct(d.identity_resolution_rate as number | null)} />
          <Metric label="Touchpoints" value={formatCount(Number(d.touchpoint_count ?? 0), timeCtx)} />
          <Metric label="Fractional conversions" value={Number(d.fractional_attributed_conversions ?? 0).toFixed(2)} />
        </div>
      </div>
    </div>
  );
}

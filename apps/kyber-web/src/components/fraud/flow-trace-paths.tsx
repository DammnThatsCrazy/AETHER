import { Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, ErrorState, LoadingState, formatCount, useTimeContext } from '@aether/ui';
import { useFlowTracePaths } from '@kyber/features/fraud/use-fraud';

interface FlowTracePathsProps {
  readonly tenantId: string;
  readonly traceId: string;
}

function fmt(v: unknown, fallback = '—'): string {
  if (v === null || v === undefined || v === '') return fallback;
  return String(v);
}

function asRec(v: unknown): Record<string, unknown> {
  return v !== null && typeof v === 'object' ? (v as Record<string, unknown>) : {};
}

function riskVariant(score: unknown): 'default' | 'warning' | 'danger' {
  const n = Number(score ?? 0);
  if (n >= 75) return 'danger';
  if (n >= 45) return 'warning';
  return 'default';
}

function patternVariant(tag: string): 'default' | 'warning' | 'danger' {
  if (['round_trip', 'mule_chain'].includes(tag)) return 'danger';
  if (['layering', 'dispersion', 'aggregation'].includes(tag)) return 'warning';
  return 'default';
}

/** One transfer's own amount and asset; an unreadable amount is never shown as zero. */
function stepAmount(step: Record<string, unknown>): string {
  const asset = step.asset_id === 'unknown' ? 'asset not stated' : fmt(step.asset_id);
  return step.amount === 'unknown' ? `Unknown amount, ${asset}` : `${fmt(step.amount)} ${asset}`;
}

type PathRow = Record<string, unknown>;

export function FlowTracePaths({ tenantId, traceId }: FlowTracePathsProps) {
  const timeCtx = useTimeContext();
  const { data, isLoading, error } = useFlowTracePaths(tenantId, traceId);

  const paths: PathRow[] = Array.isArray(data) ? data as PathRow[] : [];

  if (isLoading) return <LoadingState lines={3} />;
  if (error) return <ErrorState title="Could not load the paths" message={error} />;
  if (paths.length === 0) {
    return <EmptyState title="No paths" description="No paths found for this trace." />;
  }

  return (
    <div className="flex flex-col gap-2">
      {paths.map((path, i) => {
        const nodes = Array.isArray(path.path_nodes) ? path.path_nodes as string[] : [];
        const steps = Array.isArray(path.amounts) ? path.amounts.map(asRec) : [];
        const patterns = Array.isArray(path.pattern_tags) ? path.pattern_tags as string[] : [];
        const riskScore = path.risk_score;
        const hopCount = Number(path.hop_count ?? 0);
        const totalAmount = path.total_amount_usd;

        return (
          <Card key={fmt(path.id) || i}>
            <CardHeader className="py-2 px-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-medium text-text-primary">
                    Path {i + 1} — {hopCount} hop{hopCount !== 1 ? 's' : ''}
                  </span>
                  {patterns.map(tag => (
                    <Badge key={tag} variant={patternVariant(tag)}>{tag}</Badge>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-text-muted">
                    {typeof totalAmount === 'number' ? `$${formatCount(totalAmount, timeCtx)}` : 'No USD total'}
                  </span>
                  <Badge variant={riskVariant(riskScore)}>
                    {riskScore !== undefined ? Number(riskScore).toFixed(1) : '—'}
                  </Badge>
                </div>
              </div>
            </CardHeader>
            <CardContent className="pt-0 pb-2 px-4">
              <div className="flex items-center gap-1 flex-wrap text-[10px] font-mono text-text-secondary">
                {nodes.map((node, j) => (
                  <span key={j} className="flex items-center gap-1">
                    <span className="bg-surface-sunken px-1.5 py-0.5 rounded">
                      {fmt(node)}
                    </span>
                    {j < nodes.length - 1 && (
                      <>
                        {j < steps.length && <span>{stepAmount(asRec(steps[j]))}</span>}
                        <span className="text-text-muted">→</span>
                      </>
                    )}
                  </span>
                ))}
              </div>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

import { useNavigate } from 'react-router-dom';
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from '@aether/ui';

interface EntityNodeDrawerProps {
  readonly entityId: string;
  /** The member as the network's graph names it: kind, role and risk in this network. */
  readonly member: Record<string, unknown>;
  readonly onClose: () => void;
}

function fmt(v: unknown, fallback = '—'): string {
  if (v === null || v === undefined || v === '') return fallback;
  return String(v);
}

function riskVariant(score: unknown): 'default' | 'warning' | 'danger' {
  const n = Number(score ?? 0);
  if (n >= 75) return 'danger';
  if (n >= 45) return 'warning';
  return 'default';
}

export function EntityNodeDrawer({ entityId, member, onClose }: EntityNodeDrawerProps) {
  const navigate = useNavigate();

  return (
    <div className="fixed inset-y-0 right-0 z-50 w-96 bg-surface-raised border-l border-border-default shadow-xl flex flex-col">
      <div className="flex items-center justify-between px-4 py-3 border-b border-border-default">
        <h2 className="text-sm font-semibold text-text-primary">Entity Detail</h2>
        <Button variant="ghost" size="sm" onClick={onClose}>✕</Button>
      </div>

      <div className="flex-1 overflow-auto p-4">
        <Card>
          <CardHeader><CardTitle>In this network</CardTitle></CardHeader>
          <CardContent>
            <dl className="flex flex-col gap-1 text-xs">
              <div className="flex justify-between">
                <dt className="text-text-muted">Entity ID</dt>
                <dd className="font-mono text-text-primary">{entityId}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-text-muted">Kind</dt>
                <dd>{fmt(member.entity_type)}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-text-muted">Role</dt>
                <dd>{fmt(member.role)}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-text-muted">Risk Score</dt>
                <dd>
                  <Badge variant={riskVariant(member.risk_score)}>
                    {typeof member.risk_score === 'number' ? member.risk_score.toFixed(1) : '—'}
                  </Badge>
                </dd>
              </div>
            </dl>
          </CardContent>
        </Card>
      </div>

      <div className="border-t border-border-default px-4 py-3 flex flex-col gap-2">
        <Button
          variant="secondary"
          size="sm"
          className="w-full"
          onClick={() => navigate(`/profile360/entity/${entityId}`)}
        >
          Open Profile 360
        </Button>
        <Button
          variant="secondary"
          size="sm"
          className="w-full"
          onClick={() => navigate(`/fraud-networks/flow-trace?anchor=${encodeURIComponent(entityId)}&direction=upstream`)}
        >
          Trace Upstream
        </Button>
        <Button
          variant="secondary"
          size="sm"
          className="w-full"
          onClick={() => navigate(`/fraud-networks/flow-trace?anchor=${encodeURIComponent(entityId)}&direction=downstream`)}
        >
          Trace Downstream
        </Button>
      </div>
    </div>
  );
}

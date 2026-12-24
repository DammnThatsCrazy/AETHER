import { cn } from '@kyber/lib/utils';
import { Card, CardHeader, CardTitle, CardContent, CardFooter, StatusIndicator, useTimeContext, useNow, formatRelative } from '@aether/ui';
import { controllerLabel, type Controller, type ControllerDisplayMode, type ControllerName } from '@kyber/types';

interface ControllerCardProps {
  readonly controller: Controller;
  readonly displayMode: ControllerDisplayMode;
  readonly className?: string | undefined;
}

const THEME_COLORS: Record<ControllerName, string> = {
  governance: 'var(--color-ctrl-governance)',
  nous: 'var(--color-ctrl-char)',
  intake: 'var(--color-ctrl-intake)',
  discovery: 'var(--color-ctrl-noesis)',
  enrichment: 'var(--color-ctrl-triage)',
  verification: 'var(--color-ctrl-verification)',
  commit: 'var(--color-ctrl-commit)',
  recovery: 'var(--color-ctrl-recovery)',
  kinesis: 'var(--color-ctrl-chronicle)',
  catalyst: 'var(--color-ctrl-catalyst)',
  cycle: 'var(--color-ctrl-relay)',
};

export function ControllerCard({ controller, displayMode, className }: ControllerCardProps) {
  const timeCtx = useTimeContext();
  const now = useNow();
  const { name, health, queueDepth, workerCount, lastActivity } = controller;

  return (
    <Card className={cn('relative overflow-hidden', className)} style={{ borderLeft: `3px solid ${THEME_COLORS[name]}` }}>
      <CardHeader>
        <CardTitle className="font-mono text-xs truncate">{controllerLabel(name, displayMode)}</CardTitle>
        <StatusIndicator status={health.status} size="sm" label={health.message ?? health.status} />
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs font-mono">
          <span className="text-text-secondary">Queue</span>
          <span className="text-text-primary text-right">{queueDepth}</span>
          <span className="text-text-secondary">Workers</span>
          <span className="text-text-primary text-right">{workerCount}</span>
        </div>
      </CardContent>
      <CardFooter>
        <span className="text-xs text-text-muted font-mono">
          {lastActivity ? `Reported ${formatRelative(lastActivity, timeCtx, now)}` : 'Has not reported'}
        </span>
      </CardFooter>
    </Card>
  );
}

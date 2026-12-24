import type { CHARStatus } from '@kyber/types';
import { Card, CardContent, Badge, TerminalSeparator } from '@aether/ui';
import { cn } from '@kyber/lib/utils';

interface CHARStatusPanelProps {
  readonly status: CHARStatus;
  readonly className?: string;
}

const stateVariant: Record<CHARStatus['coordinationState'], 'success' | 'warning' | 'danger' | 'default'> = {
  nominal: 'success',
  elevated: 'warning',
  critical: 'danger',
  unknown: 'default',
};

export function CHARStatusPanel({ status, className }: CHARStatusPanelProps) {
  const { overallDirective, activePriorities, escalations, briefSummary, coordinationState } = status;

  return (
    <Card className={cn('border-l-4', coordinationState === 'critical' ? 'border-l-danger' : coordinationState === 'elevated' ? 'border-l-warning' : coordinationState === 'nominal' ? 'border-l-success' : 'border-l-border-default', className)}>
      <CardContent className="space-y-3">
        {/* Header row */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold font-mono text-accent tracking-wider">CHAR BRIEF</span>
            <Badge variant={stateVariant[coordinationState]}>
              {coordinationState.toUpperCase()}
            </Badge>
          </div>
        </div>

        {/* Overall directive */}
        <div className="bg-surface-sunken rounded px-3 py-2 font-mono text-xs text-text-primary leading-relaxed">
          <span className="text-accent select-none">&gt; </span>
          {overallDirective}
        </div>

        {/* Brief summary */}
        <p className="text-xs text-text-secondary font-mono leading-relaxed">
          {briefSummary}
        </p>

        {activePriorities.length > 0 && (
          <>
            <TerminalSeparator label="active objectives" />
            <ul className="space-y-1">
              {activePriorities.map((priority, i) => (
                <li key={i} className="text-xs font-mono text-text-primary flex gap-2">
                  <span className="text-text-muted select-none shrink-0">{String(i + 1).padStart(2, '0')}.</span>
                  <span>{priority}</span>
                </li>
              ))}
            </ul>
          </>
        )}

        {/* Escalations */}
        {escalations.length > 0 && (
          <>
            <TerminalSeparator label="blocked or failed" />
            <ul className="space-y-1">
              {escalations.map((esc, i) => (
                <li key={i} className="text-xs font-mono text-danger flex gap-2">
                  <span className="select-none shrink-0">!</span>
                  <span>{esc}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}

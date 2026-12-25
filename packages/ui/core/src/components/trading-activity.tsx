import { Badge } from './badge';
import { EmptyState } from './empty-state';
import { formatDateTime, isValidInstant, useTimeContext } from '../time';

/**
 * Reported trading activity (WO-18, ADR-015). Aether observes trading that
 * people and agents do elsewhere; it never trades, signs or moves funds.
 * Every row is a report, not a verified fact, and a read that failed is shown
 * as unavailable, never as "no trading".
 */

export type TradingActivityState = 'available' | 'empty' | 'suppressed' | 'unavailable';

export interface TradingActivityRouteStep {
  readonly role: string;
  readonly status: 'known' | 'unknown' | 'ambiguous' | string;
  readonly platform?: { readonly platform_id: string; readonly display_name: string } | null | undefined;
  readonly key?: string | undefined;
}

export interface TradingActivityItem {
  readonly observation_id: string;
  readonly kind: string;
  readonly observed_at: string;
  readonly provider: string;
  readonly market_family: string;
  readonly mode: string;
  readonly roles: readonly string[];
  readonly actor: { readonly kind: string; readonly id: string };
  readonly principal?: { readonly kind: string; readonly id: string } | null | undefined;
  readonly instrument?: string | null | undefined;
  readonly route: readonly TradingActivityRouteStep[];
  readonly consistency?: {
    readonly status: string;
    readonly reasons?: readonly string[] | undefined;
    /** Orders: what protected it, as reported. */
    readonly protection?: string | undefined;
    /** Reviews that name a checklist: gates left out and gates waived by reduced sizing. */
    readonly checklist?: {
      readonly name: string;
      readonly missing_gates?: readonly string[] | undefined;
      readonly reduced_sizing_for?: readonly string[] | undefined;
    } | undefined;
  } | null | undefined;
}

const PROTECTION_LABEL: Readonly<Record<string, string>> = {
  broker_held: 'Broker-held stop',
  intended_only: 'Intended stop only',
  none: 'No stop reported',
};

export interface TradingActivityProps {
  readonly state: TradingActivityState;
  readonly items: readonly TradingActivityItem[];
  readonly reason?: string | null;
  readonly suppressed?: number;
  readonly truncated?: boolean;
  readonly title?: string;
  readonly className?: string;
}

const MODE_VARIANT: Readonly<Record<string, 'default' | 'info' | 'warning' | 'accent'>> = {
  live: 'warning', paper: 'info', practice: 'info', backtest: 'default', unknown: 'default',
};

export const humanizeTradingKind = (kind: string): string => kind.replace(/_/g, ' ');

function stepLabel(step: TradingActivityRouteStep): string {
  if (step.status === 'known' && step.platform) return step.platform.display_name;
  if (step.status === 'ambiguous') return `${step.key ?? step.role} (ambiguous)`;
  return `${step.key ?? step.role} (unknown)`;
}

export function TradingRoute({ route }: { readonly route: readonly TradingActivityRouteStep[] }) {
  if (route.length === 0) return <span className="text-text-muted">No route reported</span>;
  return (
    <ol className="flex flex-wrap items-center gap-1 text-xs" aria-label="Route">
      {route.map((step, index) => (
        <li key={`${step.role}-${index}`} className="flex items-center gap-1">
          {index > 0 && <span aria-hidden="true" className="text-text-muted">→</span>}
          <span
            className={step.status === 'known' ? 'text-text-primary' : 'text-text-muted'}
            title={`${step.role}: ${step.status}`}
            data-route-status={step.status}
          >
            {stepLabel(step)}
          </span>
        </li>
      ))}
    </ol>
  );
}

const STATE_COPY: Readonly<Record<Exclude<TradingActivityState, 'available'>, { title: string; description: string }>> = {
  empty: { title: 'No reported trading', description: 'No trading observations have been reported for this entity.' },
  suppressed: {
    title: 'Trading activity hidden',
    description: 'Reports exist, but consent for financial activity no longer covers them.',
  },
  unavailable: {
    title: 'Trading activity unavailable',
    description: 'The read failed or trading observability is off. This does not mean there was no trading.',
  },
};

export function TradingActivity({
  state, items, reason, suppressed = 0, truncated = false, title = 'Reported trading activity', className,
}: TradingActivityProps) {
  const time = useTimeContext();
  if (state !== 'available') {
    const copy = STATE_COPY[state];
    return (
      <div className={className} data-testid="trading-activity" data-state={state}>
        <EmptyState title={copy.title} description={reason ? `${copy.description} (${reason})` : copy.description} />
      </div>
    );
  }
  return (
    <section className={className} data-testid="trading-activity" data-state={state} aria-label={title}>
      <ul className="divide-y divide-border-subtle">
        {items.map((item) => (
          <li key={item.observation_id} className="space-y-1 py-2" data-testid={`trading-observation-${item.observation_id}`}>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium capitalize text-text-primary">{humanizeTradingKind(item.kind)}</span>
              <Badge size="sm" variant={MODE_VARIANT[item.mode] ?? 'default'}>{item.mode}</Badge>
              <Badge size="sm">{item.market_family.replace(/_/g, ' ')}</Badge>
              {item.instrument && <span className="font-mono text-xs text-text-secondary">{item.instrument}</span>}
              {item.consistency?.protection && (
                <Badge size="sm" variant={item.consistency.protection === 'broker_held' ? 'success' : 'warning'}>
                  {PROTECTION_LABEL[item.consistency.protection] ?? item.consistency.protection}
                </Badge>
              )}
              {item.consistency?.checklist?.reduced_sizing_for?.length ? (
                <Badge size="sm" variant="warning">Reduced sizing</Badge>
              ) : null}
              {item.consistency?.status === 'inconsistent' && (
                <Badge size="sm" variant="danger">
                  {item.kind === 'order' ? 'Protection missing' : 'Approved with failing gate'}
                </Badge>
              )}
            </div>
            {item.consistency?.status === 'inconsistent' && item.consistency.reasons?.length ? (
              <p className="text-xs text-danger">{item.consistency.reasons.join('; ')}</p>
            ) : null}
            {item.consistency?.checklist?.missing_gates?.length ? (
              <p className="text-xs text-text-secondary">
                Gates not reported: {item.consistency.checklist.missing_gates.map(humanizeTradingKind).join(', ')}
              </p>
            ) : null}
            <TradingRoute route={item.route} />
            <div className="text-xs text-text-muted">
              {item.provider} · {isValidInstant(item.observed_at) ? formatDateTime(item.observed_at, time) : item.observed_at} · as {item.roles.join(', ')}
              {item.principal ? ` · ${item.actor.id} for ${item.principal.id}` : ''}
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-text-muted">
        As reported; not independently verified. Aether never executes trades.
        {suppressed > 0 ? ` ${suppressed} hidden by consent.` : ''}
        {truncated ? ' Showing the most recent reports only.' : ''}
      </p>
    </section>
  );
}

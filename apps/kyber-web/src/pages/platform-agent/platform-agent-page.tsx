/**
 * Platform agent: what it wants to do, what it did, and its connection.
 *
 * The agent can read the platform but change nothing until the owner approves
 * the exact change here. Its own words are labelled as such; what will really
 * happen comes from Aether and is always shown beside them.
 */

import { useCallback, useState } from 'react';
import { Badge, Button, DataTable } from '@aether/ui';
import { buildGoogleStepUpUrl } from '@kyber/features/auth';
import {
  createAgentKey,
  decideAgentAction,
  fetchAgentActions,
  fetchAgentKeys,
  PENDING_PAGE,
  revokeAgentKey,
  type AgentAction,
} from '@kyber/features/platform-agent';
import { describeAuthError } from '@kyber/lib/auth';
import { formatRelativeTime } from '@kyber/lib/utils';
import { AsyncSection, SecurityCard, SecurityPageShell, useSecurityResource } from '@kyber/pages/security';

const STATUS: Record<string, { label: string; variant: 'default' | 'success' | 'warning' | 'danger' }> = {
  approved: { label: 'Approved, not run yet', variant: 'warning' },
  running: { label: 'Running', variant: 'warning' },
  succeeded: { label: 'Done', variant: 'success' },
  failed: { label: 'Failed', variant: 'danger' },
  unverified: { label: 'Ran, result not confirmed', variant: 'warning' },
  unknown: { label: 'Outcome unknown, check it', variant: 'danger' },
  rejected: { label: 'Declined', variant: 'default' },
  cancelled: { label: 'Withdrawn', variant: 'default' },
  expired: { label: 'Expired', variant: 'default' },
};

function whatHappens(action: AgentAction): string {
  if (action.request) return `${action.request.method} ${action.request.path}`;
  return action.external ? `${action.external.operation} on ${action.external.target}` : 'Unknown';
}

function facts(action: AgentAction): string {
  const { request, external, evidence } = action;
  return JSON.stringify(
    request
      ? { customer: request.tenant_id ?? undefined, sends: request.body ?? undefined, ...evidence }
      : { ...external?.params, ...evidence },
    null,
    2,
  );
}

export function PlatformAgentPage() {
  const actions = useSecurityResource((signal) => fetchAgentActions(signal));
  const keys = useSecurityResource((signal) => fetchAgentKeys(signal));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newKey, setNewKey] = useState<string | null>(null);

  const run = useCallback(
    async (work: () => Promise<unknown>) => {
      setBusy(true);
      setError(null);
      try {
        await work();
      } catch (err) {
        setError(describeAuthError(err));
      } finally {
        await Promise.all([actions.refresh(), keys.refresh()]);
        setBusy(false);
      }
    },
    [actions, keys],
  );

  const { waiting, past } = actions.data ?? { waiting: [], past: [] };
  const live = (keys.data ?? []).filter((k) => !k.revoked_at);
  const needsSignIn = error !== null && /step-up/i.test(error);

  return (
    <SecurityPageShell
      title="Platform agent"
      description="The agent can look at anything in Aether and Kyber. It changes nothing until you approve the exact change here."
      actions={
        <Button variant="secondary" size="sm" disabled={busy} onClick={() => void run(async () => undefined)}>
          Refresh
        </Button>
      }
    >
      {error !== null && (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-xs text-danger">
          <span>{needsSignIn ? 'Sign in with Google again to confirm it is you, then try once more.' : error}</span>
          {needsSignIn && (
            <Button size="sm" onClick={() => window.location.assign(buildGoogleStepUpUrl('/platform-agent'))}>
              Confirm it is me
            </Button>
          )}
        </div>
      )}

      <AsyncSection
        isLoading={actions.isLoading && actions.data === null}
        error={actions.error}
        isForbidden={actions.isForbidden}
        isEmpty={waiting.length === 0}
        emptyTitle="Nothing is waiting for you"
        emptyDescription="Changes the agent wants to make appear here for you to approve or decline."
        onRetry={() => void actions.refresh()}
      >
        {waiting.length >= PENDING_PAGE && (
          <p className="text-xs text-warning">
            Showing the {PENDING_PAGE} oldest. Newer requests appear as you decide these.
          </p>
        )}
        {waiting.map((action) => (
          <SecurityCard key={action.action_id} title={action.title}>
            <div className="space-y-2 text-xs" data-testid="agent-action">
              <p>
                <span className="text-text-muted">What will happen: </span>
                <span className="font-mono break-all">{whatHappens(action)}</span>
                {action.request?.tenant_id && <span> for {action.request.tenant_id}</span>}
              </p>
              <p>
                <span className="text-text-muted">The agent says: </span>
                {action.reason}
              </p>
              {action.summary !== '' && <p className="whitespace-pre-wrap text-text-secondary">{action.summary}</p>}
              <details open={action.needs_confirmation}>
                <summary className="cursor-pointer text-text-muted">Full details</summary>
                <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-all font-mono">{facts(action)}</pre>
              </details>
              <div className="flex flex-wrap items-center gap-2">
                <Button size="sm" disabled={busy} onClick={() => void run(() => decideAgentAction(action, 'approve'))}>
                  Approve
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={busy}
                  onClick={() => void run(() => decideAgentAction(action, 'reject'))}
                >
                  Decline
                </Button>
                <span className="text-text-muted">
                  Asked {formatRelativeTime(action.created_at)}.
                  {action.needs_confirmation && ' This one needs a fresh Google sign-in.'}
                </span>
              </div>
            </div>
          </SecurityCard>
        ))}
      </AsyncSection>

      {past.length > 0 && (
        <SecurityCard title="Decided">
          <DataTable<AgentAction>
            data={past}
            keyExtractor={(row) => row.action_id}
            columns={[
              { key: 'title', header: 'Change', render: (row) => row.title },
              { key: 'what', header: 'Exactly', render: (row) => <span className="font-mono">{whatHappens(row)}</span> },
              {
                key: 'status',
                header: 'Status',
                render: (row) => (
                  <Badge size="sm" variant={STATUS[row.status]?.variant ?? 'default'}>
                    {STATUS[row.status]?.label ?? row.status}
                  </Badge>
                ),
              },
              {
                key: 'when',
                header: 'When',
                render: (row) => formatRelativeTime(row.finished_at ?? row.decided_at ?? row.created_at),
              },
            ]}
          />
        </SecurityCard>
      )}

      {!keys.isForbidden && keys.error === null && keys.data !== null && (
        <SecurityCard title="Connection">
          {live.map((key) => (
            <div key={key.key_id} className="flex flex-wrap items-center gap-3 text-xs">
              <span>{key.name}</span>
              <span className="text-text-muted">
                {key.last_used_at ? `Last seen ${formatRelativeTime(key.last_used_at)}` : 'Not used yet'}
              </span>
              <Button size="sm" variant="danger" disabled={busy} onClick={() => void run(() => revokeAgentKey(key.key_id))}>
                Cut off
              </Button>
            </div>
          ))}
          {newKey !== null && (
            <div className="space-y-1 text-xs" data-testid="new-agent-key">
              <p>Copy this key to the agent&apos;s server now. It is shown only once and works until you cut it off.</p>
              <code className="block break-all font-mono">{newKey}</code>
            </div>
          )}
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={() => void run(async () => setNewKey(await createAgentKey()))}
          >
            {live.length === 0 ? 'Connect the agent' : 'Create another key'}
          </Button>
        </SecurityCard>
      )}
    </SecurityPageShell>
  );
}

/**
 * Execution explain — one action's runtime story (Workstream E, T08/T14).
 *
 * Consumes GET /v1/executions/{id}/explain?run=. Attempts are listed in retry
 * order with where each ran and its cost; every value shows its grade
 * (observed, declared or unavailable). A partial total says so.
 */
import React from 'react';
import { ScrollView, StyleSheet, Text } from 'react-native';

import { Card, theme } from '@aether/mobile-ui';

import { Screen } from '../navigator';
import { projections, type ExecutionExplainProjection, type ExplainAttempt, type ExplainInstallation } from '../projections';
import { useProjection } from '../useProjection';
import { EmptyState, ErrorState, LoadingState, StatusBadge } from '../components/ScreenStatus';

function totalText(data: ExecutionExplainProjection): string {
  if (data.cost_total) return `${data.cost_total.amount} ${data.cost_total.currency}`;
  const known = Object.entries(data.known_cost_by_currency).map(([c, v]) => `${v} ${c}`).join(', ');
  return `${data.total_state === 'partial' ? 'Partial' : 'Not totalled'} (${data.total_state})${known ? `: ${known} known` : ''}`;
}

function installationText(value: ExplainInstallation | null): string {
  if (!value) return 'unknown (unavailable)';
  return `${value.installation_id}, ${[value.platform, value.state].filter(Boolean).join(', ')} (${value.grade})`;
}

function clientSaid(report: NonNullable<ExplainAttempt['client_reported']>): string {
  return Object.entries(report)
    .filter(([name, value]) => name !== 'grade' && value !== null && value !== undefined)
    .map(([name, value]) => `${name.replace(/_/g, ' ')} ${String(value)}`)
    .join(', ');
}

function ExplainContent({ data }: { data: ExecutionExplainProjection }): React.JSX.Element {
  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Text style={styles.label}>
        Agent {data.agent.agent_id ?? 'unknown'} · operator {data.agent.operator.id ?? 'unknown'} ({data.agent.operator.grade})
      </Text>
      <Text style={styles.meta}>Requested by {data.request_origin.principal_id ?? 'unknown'} ({data.request_origin.grade})</Text>
      <Text style={styles.meta}>Requested from {installationText(data.request_origin.installation)}</Text>
      {data.attempts.map((attempt, index) => (
        <Card key={attempt.invocation_id} style={styles.card}>
          <Text style={styles.title}>Attempt {index + 1} · {attempt.status ?? 'unknown'} ({attempt.grades.status})</Text>
          <Text style={styles.meta}>
            {attempt.requested_model ?? '—'} → {attempt.model ?? '—'} {attempt.model_version ?? ''} ({attempt.grades.model_version})
          </Text>
          <Text style={styles.meta}>Ran on {attempt.compute_site ?? 'unknown'} ({attempt.grades.compute_site})</Text>
          {attempt.executing_installation ? (
            <Text style={styles.meta}>Ran on device {installationText(attempt.executing_installation)}</Text>
          ) : null}
          {attempt.retry_of_invocation_id ? (
            <Text style={styles.meta}>
              Retry of {attempt.retry_of_invocation_id} ({attempt.grades.retry_of_invocation_id})
            </Text>
          ) : null}
          <Text style={styles.meta}>
            Cost {attempt.cost !== null ? `${attempt.cost} ${attempt.currency ?? ''}` : 'unknown'} ({attempt.grades.cost})
          </Text>
          {attempt.client_reported ? (
            <Text style={styles.meta}>
              Client reported ({attempt.client_reported.grade}): {clientSaid(attempt.client_reported)}
            </Text>
          ) : null}
        </Card>
      ))}
      <Text style={styles.title}>Total: {totalText(data)}</Text>
      {data.gaps.length ? <Text style={styles.meta}>Gaps: {data.gaps.map((g) => g.code).join(', ')}</Text> : null}
    </ScrollView>
  );
}

export default function ExecutionExplainScreen({ actionId, run }: { actionId: string; run: string }): React.JSX.Element {
  const { data, status, error, refresh } = useProjection(`explain:${actionId}:${run}`, () =>
    projections.getExecutionExplain(actionId, run),
  );
  return (
    <Screen title="Execution" subtitle={actionId} accessory={<StatusBadge status={status} />}>
      {status === 'loading' && data === null ? (
        <LoadingState />
      ) : status === 'error' && data === null ? (
        <ErrorState message={error?.message ?? 'This action could not be read.'} onRetry={refresh} />
      ) : data !== null ? (
        <ExplainContent data={data} />
      ) : (
        <EmptyState message="This action isn’t available right now." />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  content: { padding: theme.spacing.lg, gap: theme.spacing.md },
  card: { gap: theme.spacing.xs },
  label: { color: theme.colors.muted, fontSize: theme.type.label.fontSize },
  title: { color: theme.colors.text, fontSize: theme.type.body.fontSize, fontWeight: '600' },
  meta: { color: theme.colors.muted, fontSize: theme.type.caption.fontSize },
});

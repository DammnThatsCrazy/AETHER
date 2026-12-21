/**
 * Devices — the signed-in person's own installations (Workstream E, T05).
 *
 * Consumes GET /v1/devices for the last seven days: each installation's
 * platform, app version, the roles it played (reporter, executor, requester),
 * its last evidence time and whether it is revoked, plus coverage over the
 * installations that are not revoked. Never shows device names or push tokens.
 */
import React from 'react';
import { ScrollView, StyleSheet, Text } from 'react-native';

import { Card, theme } from '@aether/mobile-ui';

import { Screen } from '../navigator';
import { projections, type DevicesProjection } from '../projections';
import { useProjection } from '../useProjection';
import { EmptyState, ErrorState, LoadingState, StatusBadge } from '../components/ScreenStatus';

const WEEK_MS = 7 * 24 * 3600 * 1000;

function coverageText(coverage: DevicesProjection['coverage']): string {
  if (coverage.ratio === null) return 'Coverage unknown: not every source could be read.';
  return `${coverage.with_evidence} of ${coverage.eligible} active installations reported this week.`;
}

function DevicesContent({ data }: { data: DevicesProjection }): React.JSX.Element {
  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Text style={styles.label}>{coverageText(data.coverage)}</Text>
      {data.devices.length === 0 ? (
        <EmptyState message="No installations are registered for you." />
      ) : (
        data.devices.map((device) => (
          <Card key={device.installation_id} style={styles.card}>
            <Text style={styles.title}>
              {device.platform ?? 'unknown'} · {device.app_version ?? 'unknown version'}
              {device.state === 'revoked' ? ' · revoked' : ''}
            </Text>
            <Text style={styles.meta}>{device.installation_id}</Text>
            <Text style={styles.meta}>
              {device.roles.length ? `Roles: ${device.roles.join(', ')}` : 'No runtime evidence this week'}
            </Text>
            <Text style={styles.meta}>Last evidence: {device.last_evidence_at ?? 'none'}</Text>
            {device.gaps.length ? <Text style={styles.meta}>Gaps: {device.gaps.join(', ')}</Text> : null}
          </Card>
        ))
      )}
    </ScrollView>
  );
}

export default function DevicesScreen(): React.JSX.Element {
  const { data, status, error, refresh } = useProjection('devices', () => {
    const now = Date.now();
    return projections.getDevices(new Date(now - WEEK_MS).toISOString(), new Date(now).toISOString());
  });
  return (
    <Screen title="Devices" subtitle="Your installations" accessory={<StatusBadge status={status} />}>
      {status === 'loading' && data === null ? (
        <LoadingState />
      ) : status === 'error' && data === null ? (
        <ErrorState message={error?.message ?? 'Unknown error'} onRetry={refresh} />
      ) : data?.state === 'unavailable' ? (
        <ErrorState message="Your installations could not be read." onRetry={refresh} />
      ) : data !== null ? (
        <DevicesContent data={data} />
      ) : (
        <EmptyState message="Devices aren’t available right now." />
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

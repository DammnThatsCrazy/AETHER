import { useQuery } from '@aether/ui';
import type { Entity, EntityType } from '@kyber/types';
import { api } from '@kyber/lib/api/endpoints';

interface ProfileResponse {
  user_id?: string;
  events?: unknown[];
  connections?: unknown[];
  timeline?: unknown[];
  intelligence?: Record<string, unknown>;
  identifiers?: unknown[];
  [key: string]: unknown;
}

/** A row of `GET /v1/entities`. */
interface EntityRow {
  entity_id: string;
  entity_type: string;
  display_name?: string | null;
  metadata?: Record<string, unknown> | null;
  created_at?: string | null;
  updated_at?: string | null;
}

/** The kinds the entity register keeps. */
export type RegisteredEntityType = 'human' | 'agent' | 'organization' | 'system';

export function mapProfileToEntity(profile: ProfileResponse, entityId: string): Entity {
  const record = profile as Record<string, unknown>;
  const userId = profile.user_id ?? entityId;
  return {
    id: userId,
    type: (record.type as EntityType) ?? 'customer',
    name: (record.name as string) ?? userId,
    displayLabel: (record.label as string) ?? userId,
    createdAt: (record.created_at as string) ?? undefined,
    updatedAt: (record.updated_at as string) ?? undefined,
    health: {
      status: typeof record.health_status === 'string'
        ? (record.health_status as Entity['health']['status'])
        : 'unknown',
      lastChecked: (record.health_observed_at as string) ?? undefined,
    },
    trustScore: typeof record.trust_score === 'number' ? record.trust_score : null,
    riskScore: typeof record.risk_score === 'number' ? record.risk_score : null,
    anomalyScore: typeof record.anomaly_score === 'number' ? record.anomaly_score : null,
    needsHelp: typeof record.needs_help === 'boolean' ? record.needs_help : null,
    needsHelpReason: typeof record.needs_help_reason === 'string' ? record.needs_help_reason : undefined,
    tags: Array.isArray(record.tags) ? record.tags.filter((tag): tag is string => typeof tag === 'string') : [],
    metadata: {
      events: profile.events ?? [],
      connections: profile.connections ?? [],
      intelligence: profile.intelligence ?? {},
      identifiers: profile.identifiers ?? [],
    },
  };
}

export function mapRowToEntity(row: EntityRow): Entity {
  const metadata = row.metadata ?? {};
  const score = (key: string) => {
    const value = metadata[key];
    return typeof value === 'number' ? value : null;
  };
  return {
    id: row.entity_id,
    type: row.entity_type as EntityType,
    name: row.display_name || row.entity_id,
    displayLabel: row.display_name || row.entity_id,
    createdAt: row.created_at ?? undefined,
    updatedAt: row.updated_at ?? undefined,
    health: { status: 'unknown', lastChecked: undefined },
    trustScore: score('trust_score'),
    riskScore: score('risk_score'),
    anomalyScore: score('anomaly_score'),
    needsHelp: typeof metadata.needs_help === 'boolean' ? metadata.needs_help : null,
    needsHelpReason: typeof metadata.needs_help_reason === 'string' ? metadata.needs_help_reason : undefined,
    tags: Array.isArray(metadata.tags) ? metadata.tags.filter((tag): tag is string => typeof tag === 'string') : [],
    metadata,
  };
}

export function useEntityData(type: RegisteredEntityType) {
  const { data, error } = useQuery({
    key: `entities:${type}`,
    fetcher: async () => (await api.entities.list({ entity_type: type })).entities.map(row => mapRowToEntity(row as EntityRow)),
  });
  return { entities: data ?? [], isLoading: data === null && error === null, error };
}

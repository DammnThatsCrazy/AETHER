import { useQuery } from '@aether/ui';
import { api, type GeoBasis } from '@aether-app/lib/api/endpoints';

const STALE = 60_000;

export function useGeoSummary(params?: { level?: string; geo_id?: string; window?: string; basis?: GeoBasis; role?: string }) {
  const cacheKey = `geo:summary:${params?.level ?? 'global'}:${params?.geo_id ?? ''}:${params?.window ?? '30d'}:${params?.basis ?? 'current'}:${params?.role ?? ''}`;
  return useQuery({
    key: cacheKey,
    fetcher: () => api.geo.summary(params),
    staleTime: STALE,
  });
}

export function useGeoEntities(params: { level: string; geo_id: string; window?: string; basis?: GeoBasis; role?: string; limit?: number; offset?: number }) {
  const cacheKey = `geo:entities:${params.level}:${params.geo_id}:${params.window ?? '30d'}:${params.basis ?? 'current'}:${params.role ?? ''}:${params.offset ?? 0}`;
  return useQuery({
    key: cacheKey,
    fetcher: () => api.geo.entities(params),
    staleTime: STALE,
  });
}

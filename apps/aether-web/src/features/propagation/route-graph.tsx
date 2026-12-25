import { useMemo, useState } from 'react';
import { formatDateTime, useTimeContext } from '@aether/ui';
import { asList, asRecord } from '@aether-app/components/domain-intelligence';
import { INFO, INK, SURFACE, useWidth } from '../flight-recorder/drawing';

type Row = Record<string, unknown>;
/** Beyond this many members the drawing says nothing that the list below does not say better. */
export const MAX_DRAWN = 40;
const EDGE = 16;
const ROW = 34;
const TOP = 20;

export interface Member { readonly id: string; readonly at: number; readonly first: boolean }
export interface Route { readonly from: string; readonly to: string; readonly nearest: boolean }

/** Every member who entered, and every earlier one each could have seen. Nobody is picked as the source. */
export function routesOf(episode: Row): { members: Member[]; routes: Route[]; more: number } {
  const all = asList(episode.adopters).map(asRecord)
    .map(a => ({ id: String(a.subject_id), at: Date.parse(String(a.adopted_at)), first: a.subject_id === episode.seed_subject }))
    .filter(m => !Number.isNaN(m.at)).sort((a, b) => a.at - b.at || a.id.localeCompare(b.id));
  const members = all.slice(0, MAX_DRAWN);
  const drawn = new Set(members.map(m => m.id));
  const routes = asList(episode.exposed_by).map(asRecord).flatMap(m => asList(m.parents).map(asRecord)
    .map(p => ({ from: String(p.from_subject), to: String(m.subject_id), nearest: Boolean(p.on_path) })))
    .filter(r => drawn.has(r.from) && drawn.has(r.to));
  return { members, routes, more: all.length - members.length };
}

/** Rows so that no name lies over another: each member takes the first row with room at its time. */
function placed(members: readonly Member[], width: number) {
  const start = members[0]?.at ?? 0;
  const span = Math.max((members.at(-1)?.at ?? 0) - start, 1);
  const free: number[] = [];
  return members.map(m => {
    const name = m.id.length > 14 ? `${m.id.slice(0, 13)}…` : m.id;
    const room = name.length * 7 + 22;
    const x = EDGE + ((m.at - start) / span) * Math.max(width - 2 * EDGE, 1);
    const left = x + room > width;
    const from = left ? x - room : x - 8;
    let row = free.findIndex(end => end < from);
    if (row < 0) row = free.length;
    free[row] = left ? x + 8 : x + room;
    return { ...m, name, x, y: TOP + row * ROW, left };
  });
}

/** All possible routes of one episode over time. The list of possible sources below says the same in words. */
export function RouteGraph({ episode }: { readonly episode: Row }) {
  const time = useTimeContext();
  const { ref, width } = useWidth();
  const [pointed, setPointed] = useState<string | null>(null);
  const { members, routes, more } = useMemo(() => routesOf(episode), [episode]);
  if (!routes.length) return null;
  const points = placed(members, width);
  const at = new Map(points.map(p => [p.id, p]));
  const read = pointed ? at.get(pointed) : undefined;
  /** How far a route between two on one row hangs down: further for each member it passes, so routes stay apart. */
  const sag = (r: Route) => {
    const [a, b] = [at.get(r.from)!, at.get(r.to)!];
    if (a.y !== b.y) return 0;
    const passed = points.filter(p => p.y === a.y && p.x > Math.min(a.x, b.x) && p.x < Math.max(a.x, b.x)).length;
    return Math.min(10 + passed * 18, 64);
  };
  const height = Math.max(...points.map(p => p.y + 20), ...routes.map(r => at.get(r.from)!.y + sag(r) + 6));
  const near = (r: Route) => !pointed || r.from === pointed || r.to === pointed;
  return (
    <figure className="space-y-1">
      <figcaption className="text-sm break-words">
        <span className="font-medium text-text-primary">{String(episode.instrument_key)}, {String(episode.side)}</span>
        <span className="text-text-secondary"> from {formatDateTime(new Date(members[0]!.at).toISOString(), time)} to {formatDateTime(new Date(members.at(-1)!.at).toISOString(), time)}</span>
      </figcaption>
      <div ref={ref} className="overflow-hidden rounded border border-border-default bg-surface-raised [contain:inline-size]">
        <svg width={width} height={height} role="img" className="block"
          aria-label={`${members.length} members in the order they entered, with ${routes.length} possible routes between them. The list below has the same routes.`}>
          {[...routes].sort((a, b) => Number(a.nearest) - Number(b.nearest)).map(r => {
            const [a, b] = [at.get(r.from)!, at.get(r.to)!];
            const bend = Math.max(Math.abs(b.x - a.x) / 3, 12);
            const down = sag(r);
            return <path key={`${r.from}:${r.to}`} d={`M${a.x} ${a.y}C${a.x + bend} ${a.y + down} ${b.x - bend} ${b.y + down} ${b.x} ${b.y}`}
              fill="none" stroke={r.nearest ? INFO : INK} strokeWidth={r.nearest ? 2 : 1.5} strokeDasharray={r.nearest ? undefined : '4 4'}
              opacity={near(r) ? 1 : 0.15} data-route={`${r.from}>${r.to}`} />;
          })}
          {points.map(p => (
            <g key={p.id} transform={`translate(${p.x} ${p.y})`} onPointerEnter={() => setPointed(p.id)} onPointerLeave={() => setPointed(null)}>
              <circle r={14} fill="transparent" />
              <circle r={5} fill={p.first ? INFO : SURFACE} stroke={INFO} strokeWidth={2} />
              <text x={p.left ? -10 : 10} y={4} textAnchor={p.left ? 'end' : 'start'} fontSize={12} fill="var(--color-text-primary)"
                stroke={SURFACE} strokeWidth={4} paintOrder="stroke">{p.name}</text>
            </g>
          ))}
        </svg>
      </div>
      <p className="text-xs text-text-secondary">
        {read
          ? `${read.id} entered ${formatDateTime(new Date(read.at).toISOString(), time)}. Could have seen ${routes.filter(r => r.to === read.id).length} earlier members; ${routes.filter(r => r.from === read.id).length} later members could have seen this entry.`
          : <>Filled: first in. Solid: the nearest earlier member. Dashed: another one they could have seen.</>}
        {more > 0 && ` ${more} later members are not drawn.`}
      </p>
    </figure>
  );
}

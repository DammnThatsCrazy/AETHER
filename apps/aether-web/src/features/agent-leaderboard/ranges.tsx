import { INFO, INK, useWidth } from '../flight-recorder/drawing';
import type { RankedRow } from './api';

const ROW = 30;
const DRAWN = 40;
/** All and none are said only when it is so. */
export const percent = (share: number) => `${share === 0 || share === 1 ? share * 100 : Math.min(99, Math.max(1, Math.round(share * 100)))}%`;

/** Each agent's share of work that held as a mark within the range that it can lie in. Ranges that overlap show no difference. The table says the same. */
export function RangeDrawing({ rows }: { readonly rows: readonly RankedRow[] }) {
  const { ref, width } = useWidth();
  const drawn = rows.slice(0, DRAWN);
  const wide = width >= 600;
  const left = wide ? 210 : 10;
  const step = wide ? ROW : ROW + 14;
  const place = (share: number) => left + share * (width - left - 14);
  const bottom = drawn.length * step + 6;
  return (
    <figure ref={ref} className="min-w-0">
      <svg width={width} height={bottom + 20} aria-hidden="true" className="block text-xs">
        {[0, 0.25, 0.5, 0.75, 1].map(share => (
          <g key={share}>
            <path d={`M${place(share)} 0V${bottom}`} stroke="var(--color-border-default)" strokeWidth={1} />
            <text x={place(share)} y={bottom + 15} textAnchor={share === 0 ? 'start' : share === 1 ? 'end' : 'middle'} fill="var(--color-text-secondary)">{percent(share)}</text>
          </g>
        ))}
        {drawn.map((row, index) => {
          const y = index * step + (wide ? ROW / 2 : ROW / 2 + 12);
          const letters = wide ? 26 : Math.floor((width - 20) / 7);
          const name = `${row.rank}. ${row.agent}`;
          return (
            <g key={row.agent} data-range>
              <title>{`${row.agent}: ${percent(row.adjusted)}, from ${percent(row.low)} to ${percent(row.high)}`}</title>
              <text x={wide ? 0 : left} y={wide ? y + 4 : y - 11} fill="var(--color-text-primary)">{name.length > letters ? `${name.slice(0, letters - 1)}…` : name}</text>
              <path d={`M${place(row.low)} ${y}H${place(row.high)}M${place(row.low)} ${y - 5}V${y + 5}M${place(row.high)} ${y - 5}V${y + 5}`} stroke={INK} strokeWidth={2} fill="none" />
              <circle cx={place(row.adjusted)} cy={y} r={6} fill={INFO} stroke="var(--color-surface-raised)" strokeWidth={2} />
            </g>
          );
        })}
      </svg>
      <figcaption>
        <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-text-secondary">
          <li className="flex items-center gap-1.5"><svg width={18} height={18} aria-hidden="true"><circle cx={9} cy={9} r={6} fill={INFO} /></svg>Share of work that held</li>
          <li className="flex items-center gap-1.5"><svg width={26} height={18} aria-hidden="true"><path d="M2 9H24M2 4V14M24 4V14" stroke={INK} strokeWidth={2} /></svg>Where it can lie, with this much work</li>
        </ul>
        {drawn.length < rows.length && <p className="mt-1 text-text-secondary">{drawn.length} agents are drawn. The table has {rows.length}.</p>}
      </figcaption>
    </figure>
  );
}

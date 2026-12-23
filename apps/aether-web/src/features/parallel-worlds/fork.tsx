import { DANGER, INFO, INK, SURFACE, useWidth } from '../flight-recorder/drawing';
import type { Fork } from './api';

export const ROLES = [
  { key: 'used', name: 'Used' }, { key: 'opened', name: 'Would also have been open' }, { key: 'shut', name: 'Would have been closed' }, { key: 'stayed', name: 'Open either way, not used' },
] as const;
type Role = (typeof ROLES)[number]['key'];

const ROW = 30;
const DRAWN = 12;

/** Only what was used is solid. Each role has its own shape, so none depends on color. */
function Mark({ role }: { readonly role: Role }) {
  if (role === 'used') return <circle r={6} fill={INFO} />;
  if (role === 'opened') return <circle r={5.5} fill={SURFACE} stroke={INFO} strokeWidth={2} strokeDasharray="3 2" />;
  if (role === 'shut') return <path d="M-4.5-4.5 4.5 4.5M4.5-4.5-4.5 4.5" stroke={DANGER} strokeWidth={2.5} strokeLinecap="round" />;
  return <circle r={5} fill={SURFACE} stroke={INK} strokeWidth={1.75} />;
}

const LINES: Record<Role, { stroke: string; width: number; dash?: string }> = {
  used: { stroke: INFO, width: 3 }, opened: { stroke: INFO, width: 2, dash: '5 4' }, shut: { stroke: DANGER, width: 1.5, dash: '1 4' }, stayed: { stroke: INK, width: 1.25 },
};

/** The decisions as one point from which a line leads to every option. It ends there: nobody knows what came next. The table says the same. */
export function ForkDrawing({ fork }: { readonly fork: readonly Fork[] }) {
  const { ref, width } = useWidth();
  const rows = fork.slice(0, DRAWN);
  const height = rows.length * ROW + 8;
  const start = { x: 12, y: height / 2 };
  const reach = Math.max(90, Math.min(320, width * 0.35));
  const most = Math.max(...rows.map(row => ROLES.filter(role => row[role.key]).length), 1);
  const letters = Math.floor((width - reach - 14 - most * 38) / 7);
  return (
    <figure ref={ref} className="min-w-0">
      <svg width={width} height={height} aria-hidden="true" className="block text-xs">
        {rows.map((row, index) => {
          const y = 4 + index * ROW + ROW / 2;
          const roles = ROLES.filter(role => row[role.key]);
          return (
            <g key={row.option}>
              {roles.map(({ key }, lane) => {
                const end = y + (lane - (roles.length - 1) / 2) * 4;
                const { stroke, width: strokeWidth, dash } = LINES[key];
                return <path key={key} data-fork={key} fill="none" stroke={stroke} strokeWidth={strokeWidth} strokeDasharray={dash} d={`M${start.x} ${start.y}C${reach * 0.6} ${start.y} ${reach * 0.4} ${end} ${reach} ${end}`} />;
              })}
              {roles.map(({ key }, lane) => (
                <g key={key} transform={`translate(${reach + 10 + lane * 38} ${y})`}>
                  <Mark role={key} />
                  <text x={10} y={4} fill="var(--color-text-primary)">{row[key]}</text>
                </g>
              ))}
              <text x={reach + 14 + roles.length * 38} y={y + 4} fill="var(--color-text-primary)">{row.option.length > letters ? `${row.option.slice(0, Math.max(letters - 1, 6))}…` : row.option}</text>
            </g>
          );
        })}
        <circle cx={start.x} cy={start.y} r={6} fill="var(--color-text-primary)" />
      </svg>
      <figcaption>
        <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-text-secondary">
          {ROLES.filter(role => rows.some(row => row[role.key])).map(role => (
            <li key={role.key} className="flex items-center gap-1.5">
              <svg width={18} height={18} aria-hidden="true"><g transform="translate(9 9)"><Mark role={role.key} /></g></svg>{role.name}
            </li>
          ))}
        </ul>
        {rows.length < fork.length && <p className="mt-1 text-text-secondary">{rows.length} options are drawn. The table has {fork.length}.</p>}
      </figcaption>
    </figure>
  );
}

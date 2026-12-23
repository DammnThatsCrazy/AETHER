import { useId } from 'react';
import { DANGER, INFO, INK, SURFACE, WARNING } from '../flight-recorder/drawing';
import type { OptionRow } from './api';

export const PARTS = [
  { key: 'used', name: 'Used' }, { key: 'passed_over', name: 'Passed over' }, { key: 'blocked', name: 'Blocked by a rule' }, { key: 'tried', name: 'Tried' },
] as const;
type Part = (typeof PARTS)[number]['key'];

const HEIGHT = 14;

/** Only what was used is solid. Each kind of ghost is hollow and has its own edge and filling, so none depends on color. */
function Block({ part, width, hatch }: { readonly part: Part; readonly width: number; readonly hatch: string }) {
  const box = { x: 1, y: 1, width: Math.max(width - 2, 1), height: HEIGHT - 2, rx: 2 };
  if (part === 'used') return <rect {...box} x={0} y={0} width={Math.max(width, 2)} height={HEIGHT} fill={INFO} />;
  if (part === 'blocked') {
    return (
      <>
        <defs>
          <pattern id={hatch} width={5} height={5} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <path d="M0 0V5" stroke={DANGER} strokeWidth={2} />
          </pattern>
        </defs>
        <rect {...box} fill={`url(#${hatch})`} stroke={DANGER} strokeWidth={1.5} />
      </>
    );
  }
  if (part === 'tried') return <rect {...box} fill={SURFACE} stroke={WARNING} strokeWidth={2} strokeDasharray="4 2" />;
  return <rect {...box} fill={SURFACE} stroke={INK} strokeWidth={1.5} />;
}

/** One option's decisions, against the most that any option has. The numbers stand beside it in the table. */
export function Bar({ row, most, width }: { readonly row: OptionRow; readonly most: number; readonly width: number }) {
  const hatch = useId();
  let from = 0;
  return (
    <svg width={width} height={HEIGHT} aria-hidden="true" className="block">
      {PARTS.filter(part => row[part.key] > 0).map(part => {
        const size = (row[part.key] / most) * width;
        const at = from;
        from += size;
        return (
          <g key={part.key} data-part={part.key} transform={`translate(${at} 0)`}>
            <title>{`${part.name}: ${row[part.key]}`}</title>
            <Block part={part.key} width={Math.max(size - 2, 2)} hatch={hatch} />
          </g>
        );
      })}
    </svg>
  );
}

export function Legend() {
  const hatch = useId();
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-text-secondary">
      {PARTS.map(part => (
        <li key={part.key} className="flex items-center gap-1.5">
          <svg width={18} height={HEIGHT} aria-hidden="true"><Block part={part.key} width={18} hatch={`${hatch}-${part.key}`} /></svg>
          {part.name}
        </li>
      ))}
    </ul>
  );
}

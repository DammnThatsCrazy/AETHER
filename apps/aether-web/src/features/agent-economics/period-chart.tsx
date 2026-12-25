import { useState } from 'react';
import type { Period } from './api';
import { add, money, span } from './format';
import { CoveragePill, Table, TextButton } from './parts';

/** Money in, by where it came from. Order and color stay fixed whatever is shown. */
const SOURCES = [
  { key: 'independent', label: 'Independent customers', color: 'var(--econ-1)', of: (p: Period) => p.independent },
  { key: 'support', label: 'Outside support', color: 'var(--econ-2)', of: (p: Period) => add(p.seed, p.debt, p.subsidy) },
  { key: 'agents', label: 'Work for other agents', color: 'var(--econ-3)', of: (p: Period) => p.contract_income },
  { key: 'related', label: 'Related parties', color: 'var(--econ-4)', of: (p: Period) => p.related },
  { key: 'unproven', label: 'Not proven', color: 'var(--econ-5)', of: (p: Period) => add(p.unknown, p.unproven) },
] as const;
const COSTS = { key: 'spend', label: 'Costs', color: 'var(--econ-cost)' } as const;

interface Segment { key: string; label: string; color: string; units: string }

/** A net refund can make a source negative. A bar cannot show that; the table does. */
const width = (units: string, max: bigint): number => {
  const v = BigInt(units);
  return v > 0n && max > 0n ? Number((v * 10_000n) / max) / 100 : 0;
};

export function PeriodChart({ periods, unit, decimals, onOperation }: {
  periods: readonly Period[]; unit: string; decimals: number; onOperation?: (operation: string) => void;
}) {
  const [hover, setHover] = useState<{ period: number; key: string } | null>(null);
  const [table, setTable] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const show = (u: string) => money(u, decimals, unit);
  const segments = (p: Period): Segment[] => SOURCES.map(s => ({ ...s, units: s.of(p) })).filter(s => BigInt(s.units) > 0n);
  const max = periods.reduce((m, p) => {
    const received = segments(p).reduce((sum, s) => sum + BigInt(s.units), 0n);
    return [m, received, BigInt(p.spend)].reduce((a, b) => (a > b ? a : b));
  }, 0n);
  const used = SOURCES.filter(s => periods.some(p => BigInt(s.of(p)) > 0n));

  const bar = (p: Period, name: string, parts: readonly Segment[]) => (
    <div className="grid grid-cols-[4.5rem_1fr] items-center gap-2">
      <span className="text-[11px] text-text-secondary">{name}</span>
      <div className="flex h-5 gap-[2px]">
        {parts.map((s, i) => (
          <button
            key={s.key} type="button" aria-label={`${s.label}, ${span(p.start, p.end)}: ${show(s.units)}`}
            onMouseEnter={() => setHover({ period: p.index, key: s.key })} onMouseLeave={() => setHover(null)}
            onFocus={() => setHover({ period: p.index, key: s.key })} onBlur={() => setHover(null)}
            className="ae-focus relative h-full min-w-[3px] transition-opacity"
            style={{ width: `${width(s.units, max)}%`, background: s.color, borderRadius: i === parts.length - 1 ? '0 4px 4px 0' : 0,
              opacity: hover && !(hover.period === p.index && hover.key === s.key) ? 0.55 : 1 }}
          >
            {hover?.period === p.index && hover.key === s.key && (
              <span role="tooltip" className="pointer-events-none absolute bottom-full left-0 z-10 mb-1.5 whitespace-nowrap rounded-lg border border-border-default bg-surface-raised px-2.5 py-1.5 text-left text-[11px] text-text-primary shadow-lg">
                <strong className="block text-[13px] font-medium tabular-nums">{show(s.units)}</strong>{s.label}
              </span>
            )}
          </button>
        ))}
        {parts.length === 0 && <span className="self-center text-[11px] text-text-secondary">None recorded</span>}
      </div>
    </div>
  );

  return (
    <div className="econ-chart space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-text-secondary" aria-label="Legend">
          {[...used, COSTS].map(s => (
            <li key={s.key} className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-2.5 w-2.5 rounded-[3px]" style={{ background: s.color }} />{s.label}
            </li>
          ))}
        </ul>
        <TextButton onClick={() => setTable(t => !t)}><span className="text-[11px]">{table ? 'Show chart' : 'Show table'}</span></TextButton>
      </div>
      {table ? (
        <Table label="Each period in numbers" rows={periods} rowKey={p => p.start} empty="" columns={[
          { head: 'Period', cell: p => span(p.start, p.end) },
          ...SOURCES.map(s => ({ head: s.label, num: true, cell: (p: Period) => show(s.of(p)) })),
          { head: 'Costs', num: true, cell: p => show(p.spend) },
          { head: 'Left over', num: true, cell: p => show(p.independent_margin) },
          { head: 'Answer', cell: p => <CoveragePill state={p.coverage} /> },
        ]} />
      ) : (
        <ol className="space-y-5">
          {periods.map(p => (
            <li key={p.start} className="space-y-1.5" data-testid={`economics-period-${p.index}`}>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="flex items-center gap-2 text-xs text-text-primary">{span(p.start, p.end)} <CoveragePill state={p.coverage} /></span>
                <span className="text-xs text-text-secondary">
                  Customers less costs <strong className="font-medium tabular-nums text-text-primary">{show(p.independent_margin)}</strong>
                </span>
              </div>
              {bar(p, 'Money in', segments(p))}
              {bar(p, 'Costs', BigInt(p.spend) > 0n ? [{ ...COSTS, units: p.spend }] : [])}
              {onOperation && p.operations.length > 0 && (
                <div className="pl-[5rem]">
                  <TextButton onClick={() => setOpen(o => (o === p.index ? null : p.index))}>
                    <span className="text-[11px]">{open === p.index ? 'Hide' : 'Show'} the {p.operations.length} records behind this</span>
                  </TextButton>
                  {open === p.index && (
                    <ul className="mt-1.5 flex flex-wrap gap-1.5">
                      {p.operations.map(o => (
                        <li key={o}>
                          <button type="button" onClick={() => onOperation(o)} className="ae-focus rounded-full border border-border-default px-2 py-0.5 text-[11px] text-text-primary hover:bg-surface-sunken">{o}</button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

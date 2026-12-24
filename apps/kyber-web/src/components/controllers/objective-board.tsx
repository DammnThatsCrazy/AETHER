import { useState } from 'react';
import type { ControllerObjective } from '@kyber/types';
import { Badge, Select, DataTable, EmptyState } from '@aether/ui';
import { cn } from '@kyber/lib/utils';

const STATUSES = ['queued', 'active', 'paused', 'blocked', 'awaiting_review', 'completed', 'failed', 'cancelled'];
const inWords = (status: string) => status.replace(/_/g, ' ');
const STATUS_OPTIONS = [{ value: 'all', label: 'All statuses' }, ...STATUSES.map(value => ({ value, label: inWords(value) }))];

const statusVariant: Record<string, 'success' | 'danger' | 'default' | 'warning'> = {
  active: 'success',
  blocked: 'danger',
  failed: 'danger',
  paused: 'warning',
  awaiting_review: 'warning',
};

export function ObjectiveBoard({ objectives }: { readonly objectives: readonly ControllerObjective[] }) {
  const [status, setStatus] = useState('all');
  const shown = objectives.filter(o => status === 'all' || o.status === status).sort((a, b) => a.priority - b.priority);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium text-text-primary font-mono">Objectives</h3>
        <Select options={STATUS_OPTIONS} value={status} onChange={setStatus} aria-label="Objective status" />
      </div>
      {shown.length === 0 ? <EmptyState title="No objectives" /> : (
        <DataTable
          data={shown}
          keyExtractor={o => o.id}
          columns={[
            { key: 'title', header: 'Goal', render: o => <span>{o.title}</span> },
            { key: 'type', header: 'Type', render: o => <span className="font-mono">{inWords(o.type)}</span> },
            { key: 'status', header: 'Status', render: o => <Badge variant={statusVariant[o.status] ?? 'default'}>{inWords(o.status)}</Badge> },
            { key: 'priority', header: 'Priority', render: o => <span className={cn('font-mono', o.priority <= 1 && 'text-warning font-bold')}>P{o.priority}</span> },
          ]}
        />
      )}
    </div>
  );
}

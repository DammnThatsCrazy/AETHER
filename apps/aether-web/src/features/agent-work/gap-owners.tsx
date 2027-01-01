import { z } from 'zod';

/** Who can close each thing an answer leaves open (services/api/shared/agents/gap_owners.py). */
export const ownersSchema = z.record(z.string(), z.object({ owner: z.string(), next_step: z.string() })).optional();

/** One line for each kind of owner, however many gaps they can close. */
export function GapOwners({ owners = {} }: { readonly owners?: z.infer<typeof ownersSchema> }) {
  const steps = [...new Set(Object.values(owners).map(({ next_step }) => next_step))];
  if (!steps.length) return null;
  return (
    <section aria-label="Who can fill the gaps" className="text-xs text-text-secondary">
      <h2 className="font-medium text-text-primary">Who can fill the gaps</h2>
      <ul className="mt-1 space-y-1">{steps.map(step => <li key={step}>{step}</li>)}</ul>
    </section>
  );
}

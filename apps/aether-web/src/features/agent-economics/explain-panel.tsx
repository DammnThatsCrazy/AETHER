import { TonePill, type Tone } from '@aether-app/components/ae-ui';
import { useExplained, useNextEvidence, type Reading } from './api';
import { COVERAGE, day, money, scopeName, span, words } from './format';
import { Block, Loaded, TextButton } from './parts';

const STEP: Record<string, { tone: Tone; mark: string }> = {
  corroborated: { tone: 'sage', mark: '✓' }, observed: { tone: 'sage', mark: '✓' },
  claimed: { tone: 'amber', mark: '!' }, unknown: { tone: 'mute', mark: '?' }, conflicting: { tone: 'ember', mark: '✕' },
};

/** Explain this dollar: one amount, from who allowed it to how it is counted. */
export function ExplainPanel({ reading, operation, onClose }: { reading: Reading; operation: string; onClose: () => void }) {
  const query = useExplained(reading, operation);
  return (
    <Block title="Explain this amount" testId="economics-explain" action={<TextButton onClick={onClose}><span className="text-xs">Close</span></TextButton>}>
      <Loaded query={query} what="This record">{({ result }) => (
        <div className="space-y-4">
          <div>
            <p className="text-2xl font-medium">{money(result.money.amount, result.money.decimals, result.money.asset)}</p>
            <p className="text-xs text-text-secondary">{words(result.kind)}, {words(result.stage)}, {day(result.at)} · {result.operation}</p>
          </div>
          <ol className="space-y-3">
            {result.steps.map(s => {
              const look = STEP[s.state] ?? { tone: 'mute' as const, mark: '·' };
              return (
                <li key={s.step} className="grid grid-cols-[1.25rem_1fr] gap-2 text-xs">
                  <TonePill tone={look.tone} className="h-5 w-5 justify-center !px-0"><span aria-hidden="true">{look.mark}</span></TonePill>
                  <div>
                    <p className="font-medium first-letter:uppercase">{words(s.step)} <span className="font-normal text-text-secondary">{words(s.state)}</span></p>
                    <p>{s.text}</p>
                  </div>
                </li>
              );
            })}
          </ol>
          <div className="space-y-1 border-t border-border-subtle pt-3 text-xs">
            <p className="font-medium">Who acted</p>
            <p>{result.who_acted.permitted_statement}</p>
            {result.who_acted.still_unknown && <p className="text-text-secondary">Still unknown: {result.who_acted.still_unknown}</p>}
          </div>
          <div className="space-y-1 border-t border-border-subtle pt-3 text-xs">
            <p className="font-medium">{result.who_chose.question}</p>
            <p>{result.who_chose.text}</p>
            <p className="text-text-secondary">
              {[result.who_chose.approval && words(result.who_chose.approval), result.who_chose.approver_ref,
                result.who_chose.run_ref && `Run ${result.who_chose.run_ref}`,
                result.who_chose.policy_version && `Rule version ${result.who_chose.policy_version}`].filter(Boolean).join(' · ')}
            </p>
          </div>
          {result.counts_as.map(c => (
            <div key={c.as} className="space-y-1 border-t border-border-subtle pt-3 text-xs">
              <p className="font-medium">How it counts</p>
              <p>{c.text}</p>
              <p className="text-text-secondary">{c.scopes.map(scopeName).join(' · ')}</p>
            </div>
          ))}
        </div>
      )}</Loaded>
    </Block>
  );
}

/** Next best evidence: the few records that would settle the most. */
export function NextEvidencePanel({ reading, scope }: { reading: Reading; scope: string }) {
  const query = useNextEvidence(reading, scope);
  return (
    <Block title="What would settle it" note="The missing records that matter most, first." testId="economics-next">
      <Loaded query={query} what="The missing evidence">{({ asks }) => asks.length === 0
        ? <p className="text-xs text-text-secondary">Nothing is missing. The records already settle every period.</p>
        : (
          <ol className="space-y-4">
            {asks.map(a => (
              <li key={a.id} className="space-y-1.5 text-xs">
                <p className="font-medium">{a.ask}</p>
                <p className="text-text-secondary">
                  {[a.payer ?? a.operation ?? a.mandate, a.start && a.end ? span(a.start, a.end) : null,
                    a.amount_at_stake ? money(a.amount_at_stake.amount, a.amount_at_stake.decimals, a.amount_at_stake.asset) : null]
                    .filter(Boolean).join(' · ')}
                </p>
                <ul className="space-y-1">
                  {a.settles.map(s => (
                    <li key={s.answer} className="flex items-start gap-1.5">
                      <TonePill tone={COVERAGE[s.becomes]?.tone ?? 'mute'}>{COVERAGE[s.becomes]?.label ?? words(s.becomes)}</TonePill>
                      <span>{s.text}</span>
                    </li>
                  ))}
                </ul>
                <p className="text-text-secondary">Ask: {a.who_can_supply}</p>
              </li>
            ))}
          </ol>
        )}</Loaded>
    </Block>
  );
}

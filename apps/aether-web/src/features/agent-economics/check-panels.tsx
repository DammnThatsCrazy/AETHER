import { InlineNotice, SecondaryButton, TonePill, type Tone } from '@aether-app/components/ae-ui';
import { useMethods, useMinimumData, type Freshness, type Reading } from './api';
import { many, money, span, words } from './format';
import { Block, CoveragePill, Loaded, Table } from './parts';

const METHOD: Record<string, string> = {
  registry: 'Look the agent up in a public list', chain_only: 'Add up what the addresses show on the chain',
  balance: 'See if the account balance would last', inflow: 'Compare all money in with money out', instrumented: 'Aether, from your records',
};
const ORDER = Object.keys(METHOD);
const RESULT: Record<string, { label: string; tone: Tone }> = {
  right: { label: 'Right', tone: 'sage' }, wrong: { label: 'Wrong', tone: 'ember' },
  no_answer: { label: 'Could not say', tone: 'mute' }, not_settled: { label: 'Not settled yet', tone: 'amber' },
};

/** What a quicker check would have said about the last period, next to this one. */
export function MethodsBlock({ reading, scope }: { reading: Reading; scope: string }) {
  const query = useMethods(reading, scope);
  return (
    <Block title="Would a quicker check have said the same?" testId="economics-methods"
      note="Each method sees only what was known before the last period, and says whether customers will cover its costs.">
      <Loaded query={query} what="The comparison">{({ result: { forecast, actors, unit, decimals } }) => (
        <div className="space-y-3 text-xs">
          {forecast.methods.length > 0 && forecast.start && forecast.end && forecast.happened && (
            <p className="flex flex-wrap items-center gap-2">What happened in {span(forecast.start, forecast.end)}: <CoveragePill state={forecast.happened} /></p>
          )}
          {forecast.methods.length > 0 && (
            <Table label="Methods" rows={[...forecast.methods].sort((a, b) => ORDER.indexOf(a.method) - ORDER.indexOf(b.method))} rowKey={m => m.method} empty="" columns={[
              { head: 'Method', cell: m => METHOD[m.method] ?? words(m.method) },
              { head: 'It said', cell: m => m.answer ? <CoveragePill state={m.answer} /> : 'Nothing' },
              { head: 'Money it counts', num: true, cell: m => m.amount ? money(m.amount, decimals, unit) : '–' },
              { head: 'Result', cell: m => { const r = RESULT[m.result]; return <TonePill tone={r?.tone ?? 'mute'}>{r?.label ?? words(m.result)}</TonePill>; } },
            ]} />
          )}
          <p className="text-text-secondary">{forecast.text}</p>
          <p>Who acted, for {many(actors.operations, 'payment')}: an address alone names an account for {actors.named['chain_only'] ?? 0}, a public list names an agent
            for {actors.named['registry'] ?? 0}, and your records name one for {actors.named['instrumented'] ?? 0}.
            {actors.on_a_shared_account > 0 && ` ${many(actors.on_a_shared_account, 'payment')} came from an account that several agents share, which an address cannot show.`}</p>
        </div>
      )}</Loaded>
    </Block>
  );
}

/** Leaves out one group of fields at a time and counts the answers that survive. */
export function MinimumBlock({ reading }: { reading: Reading }) {
  const query = useMinimumData(reading);
  return (
    <Block title="The least data that keeps the answers" testId="economics-minimum"
      note="Each kind of data is left out in turn and every answer is worked out again. An answer that turns unknown is lost. One that says something else is wrong.">
      <Loaded query={query} what="The check">{({ result: r }) => (
        <div className="space-y-3 text-xs">
          <Table label="Without each kind of data" rows={r.groups.filter(g => g.in_use)} rowKey={g => g.group} empty="No records to check." columns={[
            { head: 'Left out', cell: g => g.label },
            { head: 'Still answered', num: true, cell: g => `${g.kept} of ${r.answers}` },
            { head: 'Now unknown', num: true, cell: g => g.lost },
            { head: 'Now wrong', num: true, cell: g => g.wrong },
          ]} />
          {r.not_needed.length > 0 && <p>You could stop sending: {r.groups.filter(g => r.not_needed.includes(g.group)).map(g => g.label.toLowerCase()).join(', ')}. No answer here uses it.</p>}
          <p>With every name replaced by a token, {r.with_tokens.kept} of {r.answers} answers stay the same.</p>
          {r.deletion.withdrawn > 0 && (
            <p>{many(r.deletion.withdrawn, 'withdrawn record')}: {r.deletion.still_holding_content === 0 ? 'no content is left' : `${r.deletion.still_holding_content} still hold content`}, and
              the answers {r.deletion.same_as_never_sent ? 'are the same as if they had never been sent' : 'still show a trace of them'}.</p>
          )}
        </div>
      )}</Loaded>
    </Block>
  );
}

/** Says when a result rests on a source that went quiet, and offers the last day it can be trusted. */
export function FreshnessNotice({ freshness, onRead }: { freshness: Freshness | undefined; onRead: (at: string) => void }) {
  const since = freshness?.since;
  if (!freshness || freshness.state === 'current' || !since) return null;
  return (
    <InlineNotice tone="amber">
      <span className="flex flex-wrap items-center gap-3" data-testid="economics-stale">
        <span><strong className="font-medium">Out of date.</strong> {freshness.text}{freshness.periods.length > 0 && ' It cannot be kept or signed until the source reports again.'}</span>
        <SecondaryButton className="!px-3 !py-1.5 text-xs" onClick={() => onRead(since)}>Read it as of that day</SecondaryButton>
      </span>
    </InlineNotice>
  );
}

import { useEffect, useId, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Button, DataTable, EmptyState, ErrorState, Input, LoadingState, Select, formatDateTime, queryCache, useMutation, useQuery, useTimeContext,
} from '@aether/ui';
import { useLastAnswer } from '@aether-app/lib/use-last-answer';
import { AskFirst } from '../case-files';
import { pageOf } from '../choice-360/api';
import { plural } from '../flight-recorder/model';
import {
  FIELDS, deleteRecipe, fetchChoices, fetchRecipes, fetchWorld, recipePage, saveRecipe, worldsOf, type Asked, type Choices, type Decision, type Fork, type Recipe, type World,
} from './api';
import { ForkDrawing, ROLES } from './fork';

const SAVED = 'worlds:recipes';
const WHAT_IFS = [
  { value: 'rule', label: 'A rule had not been there' }, { value: 'allowed', label: 'An option had been allowed' }, { value: 'refused', label: 'An option had been refused' },
  { value: 'limit', label: 'There had been a limit for each purchase' }, { value: 'option', label: 'An option had not been there' },
] as const;
type WhatIf = (typeof WHAT_IFS)[number]['value'];
const link = 'text-text-primary underline hover:no-underline';
const percent = (share: number | null) => `${Math.round((share ?? 0) * 100)}%`;
const ruleName = (rule: string, version: string | null) => `${rule}${version ? `, version ${version}` : ''}`;

/** The change as a sentence that can stand alone. */
function sentence({ change, rule, version, option, allowed, amount, currency, agent }: Asked): string {
  const said = {
    rule: `The rule ${ruleName(rule ?? '', version)}${version ? ',' : ''} had not been there`,
    permission: `${option} had been ${allowed ? 'allowed' : 'refused'}`,
    limit: `No purchase above ${amount} ${currency} had been allowed`,
    option: `${option} had not been there`,
  }[change];
  return agent ? `${said}, for ${agent}` : said;
}

function When({ at }: { readonly at: string | null }) {
  const time = useTimeContext();
  return <>{at ? formatDateTime(at, time) : 'Time not recorded'}</>;
}

/** Past decisions with one recorded rule changed. The change stands in the address, so it can be linked to. */
export function ParallelWorlds() {
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1100px] flex-col gap-6 text-sm text-text-primary sm:p-4">
      <header>
        <h1 className="text-lg font-semibold">Parallel Worlds</h1>
        <p className="text-text-secondary">
          Change one recorded rule and see which past decisions would have been open to something else. No real rule changes.
          It is worked out from what the agents reported. Aether did not verify it.
        </p>
      </header>
      <Worlds />
      <p className="border-t border-border-default pt-6 text-text-secondary">Your imported sessions are not replayed. Their files hold no rules and no full list of options.</p>
    </div>
  );
}

function Worlds() {
  const [params] = useSearchParams();
  const period = String(new URLSearchParams([...params].filter(([name, value]) => (name === 'from' || name === 'to') && value)));
  const { data: choices, error, refetch } = useQuery({ key: `worlds:choices:${period}`, fetcher: () => fetchChoices(period) });
  const recipe = params.get('recipe');
  const { data: saved } = useQuery({ key: SAVED, fetcher: fetchRecipes });
  const query = new URLSearchParams(FIELDS.flatMap(name => (params.get(name) ? [[name, params.get(name)!]] : [])));
  const asks = recipe !== null || query.has('change');
  if (!choices) return error ? <ErrorState title="Parallel Worlds could not be loaded" message="Try again in a moment." onRetry={refetch} /> : <LoadingState lines={8} />;
  if (choices === 'not_allowed') return <EmptyState title="Nothing here for this account" description="You may not see the agents of this workspace, or no agent is connected." />;
  if (!choices.options_total && !choices.rules.length && !asks) {
    return <><EmptyState title="No agent decision is recorded yet" description="A decision can be replayed here once its options are recorded." /><Saved /></>;
  }
  const opened = saved && saved !== 'not_allowed' ? saved.recipes.find(one => one.recipe_ref === recipe) : undefined;
  return (
    <>
      <Ask choices={choices} params={opened ? questionOf(opened) : params} />
      {asks && <Replayed query={query} recipe={recipe} />}
      <Saved />
    </>
  );
}

/** What a saved what-if asked, as an address says it. */
const questionOf = ({ asked, window }: Recipe) => new URLSearchParams(
  Object.entries({ ...asked, from: window.start, to: window.end }).flatMap(([name, value]) => (value === null ? [] : [[name, String(value)]])));

const asWhatIf = (params: URLSearchParams): WhatIf => {
  const change = params.get('change');
  if (change === 'permission') return params.get('allowed') === 'false' ? 'refused' : 'allowed';
  return change === 'limit' || change === 'option' ? change : 'rule';
};

function Ask({ choices, params }: { readonly choices: Choices; readonly params: URLSearchParams }) {
  const navigate = useNavigate();
  const [whatIf, setWhatIf] = useState(() => asWhatIf(params));
  const wanted = params.get('rule');
  const rules = choices.rules.map(({ rule, version }) => ({ rule, version }));
  const given = wanted ? { rule: wanted, version: params.get('version') } : null;
  if (given && !rules.some(one => one.rule === given.rule && one.version === given.version)) rules.unshift(given);
  const [rule, setRule] = useState(JSON.stringify(given ?? rules[0] ?? null));
  const [option, setOption] = useState(params.get('option') ?? '');
  const [amount, setAmount] = useState(params.get('amount') ?? '');
  const [currency, setCurrency] = useState(params.get('currency') ?? choices.currencies[0] ?? '');
  const [agent, setAgent] = useState(params.get('agent') ?? '');
  // The form follows the address and stays in place, so a replay keeps the focus.
  const address = String(params);
  const [shown, setShown] = useState(address);
  useEffect(() => {
    if (shown === address) return;
    setShown(address);
    setWhatIf(asWhatIf(params));
    setRule(JSON.stringify(given ?? rules[0] ?? null));
    setOption(params.get('option') ?? '');
    setAmount(params.get('amount') ?? '');
    setCurrency(params.get('currency') ?? choices.currencies[0] ?? '');
    setAgent(params.get('agent') ?? '');
  });
  const [listId, optionId, amountId, currencyId] = [useId(), useId(), useId(), useId()];
  const agents = agent && !choices.agents.includes(agent) ? [agent, ...choices.agents] : choices.agents;
  const ofRule = whatIf === 'rule';
  const ofLimit = whatIf === 'limit';
  const ask = (event: FormEvent) => {
    event.preventDefault();
    const { rule: name, version } = (JSON.parse(rule) ?? {}) as { rule?: string; version?: string | null };
    const change = ofRule ? { change: 'rule', rule: name, version: version ?? undefined }
      : ofLimit ? { change: 'limit', amount: amount.trim(), currency: currency.trim() }
        : { change: whatIf === 'option' ? 'option' : 'permission', option: option.trim(), allowed: whatIf === 'option' ? undefined : String(whatIf === 'allowed') };
    navigate(worldsOf({ ...change, agent, from: params.get('from') ?? undefined, to: params.get('to') ?? undefined }));
  };
  return (
    <form onSubmit={ask} aria-label="Change one rule" className="flex flex-wrap items-end gap-3">
      <Select label="What if" value={whatIf} onChange={value => setWhatIf(value as WhatIf)} options={WHAT_IFS} />
      {ofRule && (rules.length
        ? <Select label="Rule" className="max-w-full" value={rule} onChange={setRule} options={rules.map(one => ({ value: JSON.stringify(one), label: ruleName(one.rule, one.version) }))} />
        : <p className="text-text-secondary">No rule with a name is on record.</p>)}
      {!ofRule && !ofLimit && (
        <div className="flex flex-col gap-1">
          <label htmlFor={optionId} className="text-xs text-text-secondary">Option</label>
          <Input id={optionId} list={listId} required autoComplete="off" maxLength={256} value={option} onChange={event => setOption(event.target.value)} />
          <datalist id={listId}>{choices.options.map(({ name }) => <option key={name} value={name} />)}</datalist>
        </div>
      )}
      {ofLimit && (
        <>
          <div className="flex flex-col gap-1">
            <label htmlFor={amountId} className="text-xs text-text-secondary">Amount</label>
            <Input id={amountId} required inputMode="decimal" pattern="[0-9]+([.][0-9]+)?" title="A number such as 12.50" maxLength={30} value={amount} onChange={event => setAmount(event.target.value)} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={currencyId} className="text-xs text-text-secondary">Currency</label>
            <Input id={currencyId} required list={listId} maxLength={64} value={currency} onChange={event => setCurrency(event.target.value)} />
            <datalist id={listId}>{choices.currencies.map(name => <option key={name} value={name} />)}</datalist>
          </div>
        </>
      )}
      <Select label="Agent" value={agent} onChange={setAgent} options={[{ value: '', label: 'Every agent' }, ...agents.map(name => ({ value: name, label: name }))]} />
      <Button type="submit" variant="secondary" size="sm" disabled={ofRule && !rules.length}>Replay</Button>
    </form>
  );
}

function Replayed({ query, recipe }: { readonly query: URLSearchParams; readonly recipe: string | null }) {
  const { data: answer, error, refetch } = useQuery({ key: `worlds:${recipe ?? query}`, fetcher: () => fetchWorld(String(query), recipe), staleTime: 0 });
  const { shown: world, waiting } = useLastAnswer(answer, error);
  const list = useQuery({ key: SAVED, fetcher: fetchRecipes });
  const { shown: saved } = useLastAnswer(list.data, list.error);       // so that saving does not take its own note away
  const canSave = saved && saved !== 'not_allowed' && saved.can_change;
  if (!world) {
    return error ? (
      <>
        <ErrorState title="This could not be replayed" message="The question may not be complete, or the record could not be read. Try again in a moment." onRetry={refetch} />
        <Link className={link} to={worldsOf({ from: query.get('from') ?? undefined, to: query.get('to') ?? undefined })}>Start again</Link>
      </>
    ) : <LoadingState lines={6} />;
  }
  if (world === 'not_allowed' && waiting) return <LoadingState lines={6} />;
  if (world === 'not_allowed') return <EmptyState title="This what-if is gone" description="It was deleted, or this account may not see it." />;
  return (
    <>
      <p role="status" className="sr-only">{waiting ? 'Loading the next answer' : ''}</p>
      <section aria-labelledby="one-world" aria-busy={waiting} className={`flex min-w-0 flex-col gap-4 rounded border border-border-default bg-surface-raised p-4 ${waiting ? 'opacity-60' : ''}`}>
        <h2 id="one-world" className="break-words text-base font-semibold">What if: {sentence(world.asked)}</h2>
        <Answer world={world} />
        {recipe === null && canSave && world.counts.decisions > 0 && !waiting && <Save key={String(query)} query={query} />}
      </section>
    </>
  );
}

function Answer({ world }: { readonly world: World }) {
  const { counts, state, window: { start, end } } = world;
  const changed = counts.contestable + counts.narrowed + counts.closed;
  return (
    <>
      <p className="text-text-secondary">
        {start && end && <>From <When at={start} /> to <When at={end} />.</>}
        {world.source_truncated && ' Older work was not read.'}
        {world.saved_at && <> Saved on <When at={world.saved_at} />.</>}
        {world.evidence_changed && <strong className="font-medium text-text-primary"> The record has changed since this was saved, so the answer may differ.</strong>}
      </p>
      {state !== 'observed' ? (
        <p className="font-medium">{state === 'unknown' ? 'Unknown. The part of the record that was read holds no whole decision.' : 'Not observed. No agent decision is recorded in this period.'}</p>
      ) : (
        <>
          <Headline counts={counts} changed={changed} />
          {changed > 0 && <><ForkDrawing fork={world.fork} /><Options fork={world.fork} /></>}
          <NotReplayed world={world} />
          {counts.contestable > 0 && <Estimate estimate={world.estimate} />}
          {changed > 0 && <Decisions world={world} />}
        </>
      )}
    </>
  );
}

function Headline({ counts, changed }: { readonly counts: World['counts']; readonly changed: number }) {
  const { contestable, narrowed, closed, decisions, not_replayable: left } = counts;
  if (!changed) {
    return <p className="font-medium">{
      !left ? 'No decision would have been open to anything else.'
        : left === decisions ? 'Unknown. None of these decisions could be replayed.'
          : `None of the ${plural(decisions - left, 'decision', 'decisions')} that could be replayed would have been open to anything else.`
    }</p>;
  }
  return (
    <div>
      {contestable > 0 && <p className="font-medium">{contestable} of {plural(decisions, 'decision', 'decisions')} would have been open to another choice. Which option the agents would have used then is unknown.</p>}
      {closed > 0 && <p className={contestable ? undefined : 'font-medium'}>In {plural(closed, 'decision', 'decisions')} nothing would have been left open.</p>}
      {narrowed > 0 && <p className={contestable || closed ? undefined : 'font-medium'}>In {plural(narrowed, 'decision', 'decisions')} the option that was used last would have stayed open, with fewer beside it.</p>}
      <p className="mt-1 text-text-secondary">Each decision is replayed on its own. This does not say how any of them would have ended.</p>
    </div>
  );
}

function Options({ fork }: { readonly fork: readonly Fork[] }) {
  return (
    <DataTable
      caption="The options at the fork"
      columns={[
        { key: 'option', header: 'Option', render: row => <span className="break-all">{row.option}</span> },
        ...ROLES.map(role => ({ key: role.key, header: role.name, className: 'max-sm:hidden tabular-nums', render: (row: Fork) => row[role.key] })),
        { key: 'all', header: 'Decisions', className: 'sm:hidden', render: row => (
          <dl className="grid grid-cols-[1fr_auto] gap-x-3">
            {ROLES.map(role => [<dt key={role.key} className="text-text-secondary">{role.name}</dt>, <dd key={`${role.key}-n`} className="text-right tabular-nums">{row[role.key]}</dd>])}
          </dl>
        ) },
      ]}
      data={[...fork]}
      keyExtractor={row => row.option}
    />
  );
}

function NotReplayed({ world: { counts, not_replayable: why } }: { readonly world: World }) {
  const parts = [
    why.options_not_recorded && `${why.options_not_recorded} have no recorded options`,
    why.rule_not_recorded && `${why.rule_not_recorded} were refused by a rule without a recorded name`,
    why.price_not_recorded && `${why.price_not_recorded} have an option without a recorded price in this currency`,
  ].filter(Boolean);
  return (
    <p>
      {counts.not_replayable ? `${plural(counts.not_replayable, 'decision', 'decisions')} could not be replayed: ${parts.join(', and ')}.` : 'Every decision could be replayed.'}
      {counts.not_about_spending > 0 && ` ${plural(counts.not_about_spending, 'decision records', 'decisions record')} no spending, so a limit does not touch ${counts.not_about_spending === 1 ? 'it' : 'them'}.`}
    </p>
  );
}

function Estimate({ estimate }: { readonly estimate: World['estimate'] }) {
  const { state, reason, scored, needed, score, baseline, estimated, not_estimated: left, shares } = estimate;
  const scores = `It was right for ${percent(score)} of ${scored} past choices that it had not seen. Always guessing the option used most was right for ${percent(baseline)}.`;
  let text: ReactNode;
  if (state === 'unlocked') text = <>{scores} So it may say this about {plural(estimated, 'decision', 'decisions')} together. It says nothing about any one of them.{left > 0 && ` ${left} more have an option that was never open before, so nothing is known about them.`}</>;
  else if (reason === 'too_few') text = `Locked. It needs ${needed} past choices to be tested on, and there are ${scored}.`;
  else if (reason === 'not_better') text = `Locked. ${scores} That is not clearly better, so no estimate is shown.`;
  else text = `Locked. ${scores} But ${left ? `${left} of these decisions have an option that was never open before, so nothing is known about how agents choose it` : 'these are too few decisions to say something about them together'}.`;
  return (
    <section aria-labelledby="estimate" className="flex min-w-0 flex-col gap-2 rounded border border-dashed border-border-default p-4">
      <h3 id="estimate" className="font-medium">An estimate of the choice</h3>
      <p>{text}</p>
      {shares.length > 0 && (
        <DataTable
          caption="Estimated shares"
          columns={[
            { key: 'option', header: 'Option', render: row => <span className="break-all">{row.option}</span> },
            { key: 'share', header: 'Estimated share', className: 'tabular-nums', render: row => percent(row.share) },
          ]}
          data={shares}
          keyExtractor={row => row.option}
        />
      )}
    </section>
  );
}

function Decisions({ world: { decisions, decisions_total: total } }: { readonly world: World }) {
  const then = ({ opened, shut, state, list_complete: whole }: Decision) => (
    <span className="flex flex-col break-words">
      {opened.length > 0 && <span>Also open: {opened.join(', ')}</span>}
      {shut.length > 0 && <span>Closed: {shut.join(', ')}</span>}
      {state === 'closed' && <span>Nothing left open</span>}
      {!whole && <span className="text-text-secondary">The agent did not say that its list was complete.</span>}
    </span>
  );
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <DataTable
        caption="Decisions that would have been different"
        columns={[
          { key: 'decision', header: 'Decision', render: one => (
            <>
              <Link className={`${link} break-all`} to={pageOf({ decisionRef: one.decision_ref, agent: one.agent, run: one.run })}>{one.decision_ref}</Link>
              <span className="block break-all text-text-secondary">{one.agent ?? 'Agent not recorded'}</span>
              <span className="block text-text-secondary sm:hidden"><When at={one.at} /></span>
            </>
          ) },
          { key: 'used', header: 'Used', render: one => <span className="break-all">{[...one.also_used, ...(one.used ? [one.used] : [])].join(', ') || 'None'}</span> },
          { key: 'then', header: 'With the change', render: then },
          { key: 'at', header: 'When', className: 'max-sm:hidden', render: one => <When at={one.at} /> },
        ]}
        data={decisions}
        keyExtractor={one => JSON.stringify([one.agent, one.run, one.decision_ref])}
      />
      {decisions.length < total && <p className="text-text-secondary">{decisions.length} of {total} shown.</p>}
    </div>
  );
}

function Save({ query }: { readonly query: URLSearchParams }) {
  const [state, setState] = useState<'idle' | 'saved' | 'refused'>('idle');
  const { mutate, isLoading, error } = useMutation({
    mutationFn: (asked: URLSearchParams) => saveRecipe(asked),
    onSuccess: answer => { setState(answer === 'refused' ? 'refused' : 'saved'); queryCache.invalidate(SAVED); },
    onError: () => queryCache.invalidate(SAVED),
  });
  if (state === 'saved') return <p role="status">Saved. It keeps the question, not the answer: opening it works the answer out again.</p>;
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="secondary" size="sm" disabled={isLoading} onClick={() => void mutate(query)}>Save this what-if</Button>
      {(error || state === 'refused') && (
        <p role="alert">{error ? 'It is not known whether it was saved. Look at the list below.' : 'It was not saved. Your account may not save here, or 200 are saved already.'}</p>
      )}
    </div>
  );
}

function Saved() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { data: answer, error, refetch } = useQuery({ key: SAVED, fetcher: fetchRecipes });
  const { shown: data } = useLastAnswer(answer, error);
  if (data === 'not_allowed') return null;
  const done = (ref: string) => {
    queryCache.invalidate(SAVED);
    if (params.get('recipe') === ref) navigate(worldsOf(), { replace: true });
  };
  return (
    <section aria-labelledby="saved-worlds" className="flex min-w-0 flex-col gap-2">
      <h2 id="saved-worlds" className="text-base font-semibold">Saved what-ifs</h2>
      {data ? (data.recipes.length ? (
        <DataTable<Recipe>
          caption="Saved what-ifs"
          columns={[
            { key: 'question', header: 'What if', render: one => <Link className={`${link} break-words`} to={recipePage(one.recipe_ref)}>{sentence(one.asked)}</Link> },
            { key: 'saved', header: 'Saved', render: one => <When at={one.saved_at} /> },
            ...(data.can_change ? [{ key: 'delete', header: 'Delete', render: (one: Recipe) => (
              <AskFirst label="Delete" name={`Delete: ${sentence(one.asked)}`} question="Delete this for good?" act={() => deleteRecipe(one.recipe_ref)}
                failed="It could not be deleted. Your account may not delete it, or a legal hold covers it." onDone={() => done(one.recipe_ref)} />
            ) }] : []),
          ]}
          data={data.recipes}
          keyExtractor={one => one.recipe_ref}
        />
      ) : <p className="text-text-secondary">Nothing is saved yet.</p>) : error
        ? <ErrorState title="The saved what-ifs could not be loaded" message="Try again in a moment." onRetry={refetch} />
        : <LoadingState lines={2} />}
    </section>
  );
}

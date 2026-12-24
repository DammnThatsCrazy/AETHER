import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, DataTable, EmptyState, ErrorState, LoadingState, formatDateTime, useQuery, useTimeContext } from '@aether/ui';
import { pageOf } from '../choice-360/api';
import { leaderboardOf } from '../agent-leaderboard';
import { weatherOf } from '../agent-weather';
import { ghostsOf } from '../ghost-market';
import { worldsOf } from '../parallel-worlds';
import { fetchCity, type City, type Story } from './api';
import { Lanes, WORDS } from './lanes';
import { HOUR, countsAt, hoursIn, marksAt, type Row } from './model';
import { usePlay } from './use-play';

const COUNTS = [
  ['started', 'Started'], ['succeeded', WORDS.succeeded], ['reopened', 'Reopened'], ['failed', WORDS.failed], ['no_result', WORDS.no_result],
] as const;

const COLUMNS = [
  { key: 'name', header: 'Agent', render: (row: Row) => <span className="break-words">{row.name}</span> },
  ...COUNTS.map(([key, header]) => ({ key, header, className: 'max-sm:hidden', render: (row: Row) => row[key] })),
  // A phone has no room for five columns of numbers, so they stand in one.
  { key: 'all', header: 'Tasks', className: 'sm:hidden', render: (row: Row) => (
    <dl className="grid grid-cols-[1fr_auto] gap-x-3">
      {COUNTS.map(([key, header]) => [<dt key={header} className="text-text-secondary">{header}</dt>, <dd key={key} className="text-right">{row[key]}</dd>])}
    </dl>
  ) },
];

/** One made-up company of the agent city, as its own visitor sees it. */
export function AgentCity() {
  const { data, error, refetch } = useQuery<City | 'none'>({ key: 'agent-city', fetcher: fetchCity });
  if (!data) {
    return error
      ? <ErrorState title="The city could not be loaded" message="Try again in a moment." onRetry={refetch} />
      : <LoadingState lines={8} />;
  }
  if (data === 'none') {
    return (
      <EmptyState
        title="Nothing here for this account"
        description="The agent city is a set of made-up companies. Only their own visitors can open it."
      />
    );
  }
  return <Company city={data} />;
}

function Company({ city }: { readonly city: City }) {
  const time = useTimeContext();
  const { at, move, playing, toggle, still } = usePlay(hoursIn(city.window));
  const moment = Date.parse(city.window.start) + at * HOUR;
  const marks = useMemo(() => marksAt(city.tasks, moment), [city, moment]);
  const rows = useMemo(() => countsAt(city.agents, marks), [city, marks]);
  const last = hoursIn(city.window);
  const day = Math.min(Math.floor(at / 24) + 1, last / 24);
  const now = `Day ${day}, ${formatDateTime(moment, time)}`;

  return (
    <div className="flex min-w-0 flex-col gap-6 text-sm text-text-primary">
      <section className="flex min-w-0 flex-col gap-3">
        <div>
          <h2 className="text-base font-semibold">{city.company}</h2>
          <p className="text-text-secondary">{city.agents.length} agents over two weeks. Drag the slider to any moment{still ? '.' : ', or press Play.'}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {!still && <Button variant="secondary" size="sm" className="min-w-16" onClick={toggle}>{playing ? 'Pause' : 'Play'}</Button>}
          <input
            type="range" aria-label="Moment" aria-valuetext={now} min={0} max={last} step={1} value={at}
            onChange={event => move(Number(event.target.value))}
            className="h-6 min-w-0 flex-1 basis-40 cursor-pointer accent-[var(--color-text-primary)]"
          />
          <span className="w-full whitespace-nowrap tabular-nums sm:w-auto sm:min-w-64">{now}</span>
        </div>
        {still && <p className="text-text-secondary">Playing is off because this device asks for less motion. The slider shows the same moments.</p>}
        <Lanes city={city} marks={marks} moment={moment} />
      </section>

      <section aria-labelledby="city-stories" className="flex flex-col gap-3">
        <h2 id="city-stories" className="text-base font-semibold">Can you tell what happened?</h2>
        {city.stories.length
          ? city.stories.map(story => <StoryCard key={story.key} story={story} />)
          : <p className="text-text-secondary">No story can be opened in this company yet.</p>}
      </section>

      <section className="min-w-0">
        <h2 className="mb-2 text-base font-semibold">The same moment in numbers</h2>
        <DataTable caption="Tasks by agent at this moment" columns={COLUMNS} data={rows} keyExtractor={(row: Row) => row.name} />
      </section>

      <section>
        <h2 className="text-base font-semibold">See it from another company</h2>
        <p className="mb-2 text-text-secondary">Each company sees only its own work. To change company, sign out, then sign in as its visitor.</p>
        <ul aria-label="Other companies" className="flex flex-col gap-1">
          {city.companies.filter(company => !company.current).map(company => (
            <li key={company.name}>{company.name}: <span className="break-all text-text-secondary">{company.sign_in}</span></li>
          ))}
        </ul>
      </section>
    </div>
  );
}

/** Asks first, so the visitor can look at the evidence before reading the answer. */
function StoryCard({ story }: { readonly story: Story }) {
  const [shown, setShown] = useState(false);
  const { decision, ghosts, weather, worlds, leaderboard } = story;
  const page = decision && pageOf({ decisionRef: decision.ref, agent: decision.agent, run: decision.run });
  const evidence = leaderboard ? leaderboardOf() : page ? page
    : ghosts ? ghostsOf(ghosts.option) : weather ? weatherOf(weather) : null;
  return (
    <article className="rounded border border-border-default bg-surface-raised p-4">
      <h3 className="font-medium">{story.title}</h3>
      <p className="mt-1">{story.question}</p>
      {shown && <p className="mt-2 border-l-2 border-border-default pl-3">{story.answer}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <Button variant="secondary" size="sm" aria-expanded={shown} onClick={() => setShown(!shown)}>{shown ? 'Hide the answer' : 'Show the answer'}</Button>
        {evidence && <Link className="underline hover:no-underline" to={evidence}>Look at the evidence</Link>}
        {leaderboard && page && <Link className="underline hover:no-underline" to={page}>Walk back from one that came back</Link>}
        {worlds && <Link className="underline hover:no-underline" to={worldsOf(worlds)}>Replay it without the rule</Link>}
      </div>
    </article>
  );
}

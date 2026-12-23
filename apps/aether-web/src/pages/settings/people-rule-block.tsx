import { useState } from 'react';
import { useMutation, useQuery } from '@aether/ui';
import { ChoiceChip, InlineNotice } from '@aether-app/components/ae-ui';
import { PEOPLE, fetchPeopleRule, savePeopleRule, type People, type PeopleRule } from '@aether-app/features/choice-360/api';
import { PEOPLE_NAMES } from '@aether-app/features/choice-360/words';
import { SettingsBlock, SettingsRow } from './settings-hubs';

const KEY = 'choice-360:people-rule';
const SMALLEST = 5;
const LARGEST = 10_000;
const MEANS = 'Groups only names a segment or cohort. Work only names the person. Full adds what they did around that time, if they gave the agent its permission and consent to it, and writes each view to the audit log.';

/** How far Choice 360 may show the person that an agent worked for. Absent where Choice 360 is off. */
export function PeopleRuleBlock() {
  const { data, error } = useQuery<PeopleRule | 'absent'>({ key: KEY, fetcher: fetchPeopleRule, staleTime: 0 });
  if (data === 'absent' || (!data && !error)) return null;
  return (
    <SettingsBlock title="People in Choice 360" sub="The most that anyone here can see about the person an agent worked for." testId="settings-people-rule">
      {data ? <Rule key={`${data.ceiling}:${data.group_floor}`} rule={data} /> : <InlineNotice>This rule could not be read right now.</InlineNotice>}
    </SettingsBlock>
  );
}

function Rule({ rule }: { readonly rule: PeopleRule }) {
  const [ceiling, setCeiling] = useState<People>(rule.ceiling);
  const [floor, setFloor] = useState(String(rule.group_floor));
  const { mutate: save, isLoading: saving, error, data: saved } = useMutation({ mutationFn: savePeopleRule });
  const [touched, setTouched] = useState(false);
  const size = Number(floor);
  const valid = floor.trim() !== '' && Number.isInteger(size) && size >= SMALLEST && size <= LARGEST;
  const change = (apply: () => void) => { apply(); setTouched(true); };

  if (!rule.can_change) {
    return (
      <>
        <SettingsRow label="Most that can be shown" description={MEANS}><span className="text-[13px]">{PEOPLE_NAMES[rule.ceiling]}</span></SettingsRow>
        <SettingsRow label="Smallest group that can be named"><span className="text-[13px]">{rule.group_floor} people</span></SettingsRow>
      </>
    );
  }
  return (
    <>
      <SettingsRow label="Most that can be shown" description={MEANS}>
        {PEOPLE.map(name => (
          <ChoiceChip key={name} size="sm" selected={ceiling === name} onClick={() => change(() => setCeiling(name))}>{PEOPLE_NAMES[name]}</ChoiceChip>
        ))}
      </SettingsRow>
      <SettingsRow label="Smallest group that can be named" description="A smaller group is never named. You can raise this, and it cannot go under 5.">
        <input
          type="number"
          min={SMALLEST}
          max={LARGEST}
          step={1}
          aria-label="Smallest group that can be named"
          aria-invalid={!valid}
          aria-describedby={valid ? undefined : 'people-rule-floor'}
          className="ae-focus w-[96px] rounded-[10px] border px-3 py-1.5 text-[13px]"
          style={{ background: 'var(--ae-glass-card)', borderColor: 'var(--ae-edge)', color: 'var(--ae-ink)' }}
          value={floor}
          onChange={event => change(() => setFloor(event.target.value))}
        />
        {!valid && <span id="people-rule-floor" className="text-[12px]">Use a whole number from 5 to 10,000.</span>}
      </SettingsRow>
      <div className="flex flex-wrap items-center gap-3 pt-1">
        <button
          type="button"
          className="ae-btn-primary ae-focus whitespace-nowrap px-3.5 py-2 text-[12px]"
          disabled={!valid || saving}
          onClick={() => { setTouched(false); void save({ ceiling, group_floor: size }); }}
        >
          Save
        </button>
        {!touched && !saving && error && <InlineNotice tone="ember">Not saved. The rule is unchanged.</InlineNotice>}
        {!touched && !saving && !error && saved && <span role="status" className="text-[12px]">Saved.</span>}
      </div>
    </>
  );
}

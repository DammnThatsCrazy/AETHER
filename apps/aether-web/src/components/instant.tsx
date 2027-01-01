import { formatDate, formatInstant, useTimeContext } from '@aether/ui';

/** A recorded time in the clock this person chose. A value that is no time is shown as it was recorded. */
export function Instant({ at, dayOnly = false }: { readonly at: string; readonly dayOnly?: boolean }) {
  const clock = useTimeContext();
  if (Number.isNaN(Date.parse(at))) return <>{at}</>;
  return <time dateTime={at}>{(dayOnly ? formatDate : formatInstant)(at, clock)}</time>;
}

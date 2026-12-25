/** Canonical validation for ISO instants accepted by shareable UI state. */
export function isValidInstant(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)
    && Number.isFinite(Date.parse(value));
}

const RFC3339 = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,9})?(Z|[+-]\d{2}:\d{2})$/;

/**
 * Strict RFC 3339 instant: seconds and a zone are required, the calendar date
 * must exist (no 30 February), and hours, minutes, seconds and offset must be
 * in range. Matches the Access Kit's ``isRealRfc3339``, so both 360 clients
 * accept exactly the same server instants.
 */
export function isRfc3339Instant(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  const match = RFC3339.exec(value);
  if (!match) return false;
  const [, year, month, day, hour, minute, second, offset] = match;
  if (Number(hour) > 23 || Number(minute) > 59 || Number(second) > 59) return false;
  if (offset !== 'Z') {
    const [offsetHour, offsetMinute] = offset!.slice(1).split(':').map(Number);
    if (offsetHour! > 23 || offsetMinute! > 59) return false;
  }
  const y = Number(year);
  const mo = Number(month);
  const d = Number(day);
  const calendar = new Date(Date.UTC(y, mo - 1, d));
  return calendar.getUTCFullYear() === y && calendar.getUTCMonth() === mo - 1 && calendar.getUTCDate() === d;
}

/** Validate an IANA time-zone identifier through the platform formatter. */
export function isValidTimeZone(value: string): boolean {
  if (value.includes('..') || value.startsWith('/')) return false;
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: value }).format();
    return true;
  } catch {
    return false;
  }
}

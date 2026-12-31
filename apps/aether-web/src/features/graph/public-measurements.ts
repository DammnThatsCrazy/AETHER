import guide from '../../../../../packages/sdk/python/examples/mcp/measurements.json';

type Sample = {
  provider: string; activity: string; channel: string;
  public_sample?: boolean | undefined;
  dimensions: Record<string,string | undefined>;
  metric_units?: Record<string,string | undefined> | undefined;
  source?: { server:string; tool:string; integration:string } | undefined;
  server_name?: string; tool_name?: string; integration_id?: string;
};
type Reader = [string,string,string,Record<string,string | string[]>];
const readers = Object.entries(guide.readers) as [string,Reader][];
const profiles: Record<string,Record<string,string | null>> = guide.profiles;

// A reader label is a display hint. It must never change an observation or a calculation.
export function measurementUnit(row: Sample, metric: string): string {
  const explicit = row.metric_units?.[metric];
  if (typeof explicit === 'string') return explicit;
  if (!row.public_sample) return '';
  const integration = row.source?.integration ?? row.integration_id;
  if (integration !== row.provider + '-' + row.activity + '-v1') return '';
  const server = row.source?.server ?? row.server_name;
  const tool = row.source?.tool ?? row.tool_name;
  const reader = readers.find(([name,[provider,activity,,dims]]) =>
    row.provider === provider && row.activity === activity &&
    ((row.channel === 'rest' && server === provider && tool === activity) ||
      (row.channel === 'mcp' && server === 'aether-public' && tool === 'aether_'+name)) &&
    Object.keys(dims).length === Object.keys(row.dimensions).length &&
    Object.entries(dims).every(([key,expected]) => {
      const actual = row.dimensions[key];
      return actual && (Array.isArray(expected) ? expected.includes(actual) : expected === '*' || actual === expected);
    }));
  if (!reader) return '';
  const unit = profiles[reader[1][2]]?.[metric];
  if (unit === null) return '(unit unconfirmed)';
  if (typeof unit !== 'string') return '';
  const value = unit.startsWith('@') ? row.dimensions[unit.slice(1)] : unit;
  return value ? value + ' (reader guide)' : '';
}

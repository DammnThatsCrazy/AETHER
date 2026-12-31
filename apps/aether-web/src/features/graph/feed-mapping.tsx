import { useId, useState } from 'react';
import { blankMetric, blankPlan, buildPlan, categories, dimensions, discovery, example, rowFields, stages, suggestFields, type PlanDraft } from './feed-plan';

const input = 'mt-1 block w-full min-w-0 rounded-md bg-surface-base p-2 border border-border-default';
const group = 'grid gap-2 grid-cols-[repeat(auto-fit,minmax(min(100%,10rem),1fr))]';
const action = 'underline font-semibold cursor-pointer';
type Key = Exclude<keyof PlanDraft, 'metrics'>;

function parseTool(line: string) {
  try { return discovery.parse(JSON.parse(line)); }
  catch { return undefined; }
}

export function FeedMapping() {
  const [draft,set] = useState(blankPlan);
  const [line,show] = useState('');
  const id = useId();
  const tool = parseTool(line);
  const mcp = draft.reader === 'mcp';
  const suggested = tool && suggestFields(tool);
  const hints = rowFields(tool?.output_examples ?? [], draft.rows, draft.shape);
  const result = buildPlan(draft);
  const field = (key: Key, label: string, placeholder = '', suggest = false) =>
    <label>{label}<input className={input} value={draft[key]} placeholder={placeholder} autoComplete="off"
      maxLength={512} list={suggest ? id : undefined} onChange={e => set({...draft, [key]: e.target.value})}/></label>;
  const select = (key: Key, label: string, choices: readonly string[]) =>
    <label>{label}<select className={input} value={draft[key]} onChange={e => set({...draft, [key]: e.target.value})}>
      {choices.map(value => <option key={value} value={value}>{value || 'Skip status'}</option>)}
    </select></label>;
  const reset = (next: PlanDraft) => { set(next); show(''); };
  return <details className="text-xs">
    <summary className="cursor-pointer font-semibold">Map another MCP tool or JSON export</summary>
    <div className="my-3 space-y-3">
      <p>Use field names only. Keep credentials, account IDs and raw records out of this form. The plan stays in this tab until you download it.</p>
      <div className="flex flex-wrap gap-3">
        <button type="button" className={action} onClick={() => reset(example)}>Try synthetic fills</button>
        <button type="button" className={action} onClick={() => reset(blankPlan)}>Clear mapping</button>
      </div>
      <div className={group}>
        <label>Reader<select className={input} value={draft.reader} onChange={e => {
          const reader = e.target.value;
          reset({...blankPlan, reader, tool: reader === 'mcp' ? '' : reader === 'rest' ? 'read_resource' : 'read_export'});
        }}>
          <option value="export">Local JSON export</option><option value="mcp">Read-only MCP tool</option><option value="rest">HTTPS GET resource</option>
        </select></label>
        <label>Attribution<select className={input} value={draft.scope} onChange={e => set({...draft,scope:e.target.value,namespace:'',references:''})}>
          <option value="private">Private · one actor</option><option value="public">Public · context only</option>
        </select></label>
      </div>
      {mcp ? <>
        <p>Set MCP_URL and optionally MCP_TOKEN locally. Review the tool permissions. To suggest fields, copy one output line from</p>
        <code className="block break-all select-all">python examples/mcp/workflow.py --discover MCP</code>
        <label className="block">Discovery line (optional)<textarea className={input} value={line} rows={2} maxLength={65536}
          autoComplete="off" onChange={e => {
            const value = e.target.value;
            show(value);
            set({...draft,tool:parseTool(value)?.name ?? ''});
          }}/></label>
        {line && !tool && <p role="alert">Use one discovery line with tool and field names only.</p>}
        {tool && <p className="break-words">Required inputs to set locally in arguments · {tool.required.join(', ') || 'None'}
          <br/>Output paths · {tool.output_examples.join(' · ') || 'Check the provider schema'}</p>}
        {suggested && <div className="space-y-1">
          <button type="button" className={action} onClick={() => set({...draft,...suggested})}>Suggest fields from schema</button>
          <p>Replaces row, metric and pagination inputs. Verify keys and times, then supply units. No identities are inferred.</p>
        </div>}
        <div className={group}>{field('server','Server alias')}{field('tool','Read tool')}</div>
      </> : draft.reader === 'rest' ? <>
        {field('env','Local environment prefix','SOURCE')}
        <p>Set the approved HTTPS resource locally in PREFIX_URL. Optional PREFIX_TOKEN and PREFIX_API_KEY stay local. Replace PREFIX with the alias above.</p>
        <div className={group}>{field('server','Server alias')}{field('tool','Resource alias')}</div>
      </> : field('file','JSON file beside the plan','export.json')}
      <div className={group}>
        {field('provider','Provider','my_venue')}{field('integration','Stable stream alias','desk-01')}
        {select('category','Category',categories)}{field('activity','Activity','fill')}
      </div>
      <p>Keep the stream alias stable on retries and separate across accounts. Paths use JSON Pointer. Leave rows blank for the root. All other record paths start inside one row.</p>
      <datalist id={id}>{hints.map(h => <option key={h} value={h}/>)}</datalist>
      <div className={group}>
        {select('shape','Row shape',['list','object','values'])}{field('rows','Rows path','/data/fills')}
        {field('ids','ID paths, comma separated','/id,/sequence',true)}{field('timestamp','Event time path','/time',true)}
      </div>
      <p>Use decimal strings or integers. A fixed unit applies to every row. Supply a unit path to verify the source code on each row.</p>
      {draft.metrics.map((metric,index) => {
        const part = (key: keyof typeof metric, label: string, hint: string) =>
          <label>{label}<input className={input} value={metric[key]} placeholder={hint} autoComplete="off" maxLength={512}
            list={key === 'path' || key === 'unitPath' ? id : undefined}
            onChange={e => set({...draft, metrics: draft.metrics.map((m,i) => i === index ? {...m,[key]:e.target.value} : m)})}/></label>;
        return <fieldset key={index} className="min-w-0">
          <legend className="font-semibold">Metric {index+1}</legend>
          <div className={group}>
            {part('name','Metric name','trading_commission')}{part('path','Value path','/fee')}
            {part('unit','Unit','USD')}{part('unitPath','Unit path (optional)','/asset')}
          </div>
          {draft.metrics.length > 1 && <button type="button" className={action}
            onClick={() => set({...draft, metrics:draft.metrics.filter((_,i) => i !== index)})}>Remove metric {index+1}</button>}
        </fieldset>;
      })}
      {draft.metrics.length < 24 && <button type="button" className={action}
        onClick={() => set({...draft,metrics:[...draft.metrics,blankMetric]})}>Add metric</button>}
      <details>
        <summary className={action}>Dimensions, status and freshness</summary>
        <p className="my-2">Use dimensions shared by all rows. An unmapped status stops the preview.</p>
        <div className={group}>
          {dimensions.map(k => <div key={k}>{field(k,k)}</div>)}
          {field('stagePath','Status path','/status',true)}{field('stageValue','Source status','complete')}
          {select('stage','Graph stage',['',...stages])}{field('maxAge','Freshness in seconds','3600')}
        </div>
      </details>
      {draft.scope === 'private' && <details>
        <summary className={action}>Match the same event across sources</summary>
        <p className="my-2">Only use an agreed namespace and shared event reference. Never match on price or time alone.</p>
        <div className={group}>{field('namespace','Event namespace','payment-v1')}{field('references','Reference paths, comma separated','/payment_id',true)}</div>
      </details>}
      {draft.reader !== 'export' && <details>
        <summary className={action}>Pagination and history</summary>
        <p>Use a response-level cursor and its input name. Time arguments apply only to SDK backfills.</p>
        <div className={group}>{field('cursor','Next cursor path','/next')}{field('cursorArg','Cursor argument','cursor')}
          {field('start','Start argument','since')}{field('end','End argument','until')}</div>
      </details>}
      {result.json && (!line || tool?.name === draft.tool) ? <>
        <details><summary className={action}>Review mapping</summary><pre className="max-h-52 overflow-auto">{result.json}</pre></details>
        <a className={action} download="custom.plan.json" href={'data:application/json;charset=utf-8,'+encodeURIComponent(result.json)}>Download source plan</a>
        <p>Save in the extracted starter folder. {draft.reader !== 'export' && 'Add any required read arguments in the local file. '}Check the read before starting the bridge. Each command can read your source.</p>
        <code className="block break-all select-all">python examples/mcp/workflow.py --check-plan custom.plan.json</code>
        <code className="block break-all select-all">python examples/mcp/graph_server.py --origin {window.location.origin} --plan custom.plan.json</code>
        <p>Connect the bridge below and choose the custom source. Keep synthetic data out of real graphs.</p>
      </> : <p>{result.error || 'Check the discovery line and matching tool name.'}</p>}
    </div>
  </details>;
}

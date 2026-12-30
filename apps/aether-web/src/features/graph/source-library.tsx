import { useState } from 'react';
import library from '../../../../../packages/sdk/python/examples/mcp/library.json';

const sources = Object.entries(library.profiles).flatMap(([profile,spec]) =>
  spec.providers.map(provider => ({ profile, provider, ...spec })));
const names = new Set(sources.map(s => s.provider));
const input = 'p-2 rounded-md text-xs border border-border-default bg-surface-base';

export function SourceLibrary() {
  const [search,setSearch] = useState('');
  const [network,setNetwork] = useState('');
  const filtered = sources.filter(s => [s.provider,s.profile,s.category,s.activity,...Object.keys(s.metrics)]
    .join(' ').replace(/_/g,' ').includes(search.toLowerCase().trim().replace(/_/g,' ')));
  return <details className="text-xs">
    <summary className="cursor-pointer font-semibold">Browse {names.size} source templates</summary>
    <p className="my-2">Templates describe the fields your approved tool or export must supply. Live readers appear when you connect. Generate a sample in the starter folder, then review the mapping before using real records.</p>
    <div className="flex gap-2 items-center flex-wrap">
      <input type="search" aria-label="Find provider or metric" className={input} placeholder="Find provider or metric" value={search} onChange={e=>setSearch(e.target.value)} />
      <select aria-label="Template network" className={input} value={network} onChange={e=>setNetwork(e.target.value)}>
        <option value="">No network dimension</option>
        {library.networks.map(n=><option key={n}>{n}</option>)}
      </select>
      <span>{filtered.length} mappings</span>
    </div>
    <div className="mt-2 max-h-44 overflow-auto">
      {filtered.map(s=><details className="py-1.5 border-t border-border-default" key={s.provider+s.profile}>
        <summary className="cursor-pointer">{s.provider} · {s.activity.replace(/_/g,' ')} · {s.public_sample ? 'public context' : 'private'}</summary>
        <p>{Object.entries(s.metrics).map(([name,unit])=>name+' ('+unit+')').join(' · ')}</p>
        <code className="break-all select-all">python examples/mcp/workflow.py --template {s.profile} {s.provider}{network && ' --network '+network}</code>
      </details>)}
    </div>
  </details>;
}

import { memo, useState } from 'react';
import { FeedMapping } from './feed-mapping';
import library from '../../../../../packages/sdk/python/examples/mcp/library.json';

const sources = Object.entries(library.profiles).flatMap(([profile,spec]) =>
  spec.providers.map(provider => ({ profile, provider, ...spec })));
const accounts = [
  { name: 'coinbase', label: 'Coinbase Advanced Trade fills', symbols: ['ETH-USD', 'BTC-USD'] },
  { name: 'kraken', label: 'Kraken spot trades', symbols: ['XETHZUSD', 'XXBTZUSD'] },
  { name: 'robinhood', label: 'Robinhood Crypto filled orders', symbols: ['ETH-USD', 'BTC-USD'] },
];
const names = new Set(sources.map(s => s.provider));
const input = 'p-2 rounded-md text-xs border border-border-default bg-surface-base';

export const SourceLibrary = memo(function SourceLibrary() {
  const [browsing, setBrowsing] = useState(false);
  const [account, setAccount] = useState(accounts[0]!);
  const [symbol, setSymbol] = useState(account.symbols[0]!);
  const [search,setSearch] = useState('');
  const [network,setNetwork] = useState('');
  const filtered = sources.filter(s => [s.provider,s.profile,s.category,s.activity,...Object.keys(s.metrics)]
    .join(' ').replace(/_/g,' ').includes(search.toLowerCase().trim().replace(/_/g,' ')));
  return <>
    <FeedMapping />
    <details className="text-xs">
      <summary className="cursor-pointer font-semibold">Connect private account history</summary>
      <p className="my-2">Generate a local read plan for the last 24 hours. These experimental readers were tested with simulated accounts. Keep credentials on this device.</p>
      <div className="flex flex-wrap gap-2">
        <select className={input} aria-label="Account history reader" value={account.name}
          onChange={e => {
            const next = accounts.find(a => a.name === e.target.value)!;
            setAccount(next);
            setSymbol(next.symbols[0]!);
          }}>
          {accounts.map(a => <option key={a.name} value={a.name}>{a.label}</option>)}
        </select>
        <select className={input} aria-label="Account instrument" value={symbol} onChange={e => setSymbol(e.target.value)}>
          {account.symbols.map(s => <option key={s}>{s}</option>)}
        </select>
      </div>
      <p className="my-2">From the starter folder, create a new plan. Review the account identifiers, permissions and fee units in the integration guide before starting the bridge.</p>
      <code className="block break-words select-all">python examples/mcp/workflow.py --account-plan {account.name} {symbol} &gt; {account.name}.plan.json</code>
      <code className="block break-words select-all">python examples/mcp/graph_server.py --origin {window.location.origin} --plan {account.name}.plan.json</code>
    </details>
    <details className="text-xs" onToggle={e => {
      if (e.currentTarget === e.target) setBrowsing(e.currentTarget.open);
    }}>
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
      {browsing && filtered.map(s=><details className="py-1.5 border-t border-border-default" key={s.provider+s.profile}>
        <summary className="cursor-pointer">{s.provider} · {s.activity.replace(/_/g,' ')} · {s.public_sample ? 'public context' : 'private'}</summary>
        <p>{Object.entries(s.metrics).map(([name,unit])=>name+' ('+unit+')').join(' · ')}</p>
        <code className="break-all select-all">python examples/mcp/workflow.py --template {s.profile} {s.provider}{network && ' --network '+network}</code>
      </details>)}
    </div>
  </details></>;
});

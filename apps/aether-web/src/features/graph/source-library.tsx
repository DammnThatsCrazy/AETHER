import { memo, useState } from 'react';
import { FeedMapping } from './feed-mapping';
import library from '../../../../../packages/sdk/python/examples/mcp/library.json';

const sources = Object.entries(library.profiles).flatMap(([profile,spec]) =>
  spec.providers.map(provider => ({ profile, provider, ...spec })));
const accounts = [
  { name: 'coinbase', label: 'Coinbase Advanced Trade fills', symbols: ['ETH-USD', 'BTC-USD'] },
  { name: 'kraken', label: 'Kraken spot trades', symbols: ['XETHZUSD', 'XXBTZUSD'] },
  { name: 'alpaca', label: 'Alpaca equity fills', symbols: ['AAPL', 'MSFT', 'SPY'] },
  { name: 'okx', label: 'OKX spot fills', symbols: ['BTC-USDT', 'ETH-USDT'] },
  { name: 'binance', label: 'Binance spot trades', symbols: ['BTCUSDT', 'ETHUSDT'] },
  { name: 'bybit', label: 'Bybit linear executions', symbols: ['ETHUSDT', 'BTCUSDT'] },
  { name: 'hyperliquid', label: 'Hyperliquid perpetual fills', symbols: ['ETH', 'BTC', 'SOL'] },
  { name: 'gemini', label: 'Gemini spot trades', symbols: ['ETHUSD', 'BTCUSD'] },
  { name: 'bitget', label: 'Bitget spot fills', symbols: ['ETHUSDT', 'BTCUSDT'] },
  { name: 'kucoin', label: 'KuCoin spot fills', symbols: ['ETH-USDT', 'BTC-USDT'] },
  { name: 'gateio', label: 'Gate spot trades', symbols: ['ETH_USDT', 'BTC_USDT'] },
  { name: 'deribit', label: 'Deribit perpetual trades', symbols: ['ETH_USDC-PERPETUAL', 'BTC_USDC-PERPETUAL'] },
  { name: 'dydx', label: 'dYdX perpetual fills', symbols: ['ETH-USD', 'BTC-USD'] },
  { name: 'robinhood', label: 'Robinhood Crypto filled orders', symbols: ['ETH-USD', 'BTC-USD'] },
];
const workflow = 'python examples/mcp/workflow.py';
const connectors = [
  { id: 'openapi', label: 'REST API with an OpenAPI document',
    note: 'Lists read operations, then drafts a mapping. Confirm every item the draft leaves open, above all units.',
    steps: [`${workflow} --openapi api.json`, `${workflow} --openapi api.json --operation listTransfers --provider acme --env ACME > acme.plan.json`], plan: 'acme' },
  { id: 'graphql', label: 'GraphQL API or indexer',
    note: 'Set INDEXER_URL first. The draft requests only the fields it maps and never sends a mutation.',
    steps: [`${workflow} --graphql-schema INDEXER > schema.json`, `${workflow} --graphql schema.json --operation transfers --provider the_graph --env INDEXER > indexer.plan.json`], plan: 'indexer' },
  { id: 'stream', label: 'Live trade stream',
    note: 'Public trades over WebSocket. A sequence gap or disconnect fails the sample instead of hiding missing trades.',
    steps: [`${workflow} --stream-plan coinbase BTC-USD > stream.plan.json`], plan: 'stream' },
  { id: 'positions', label: 'Positions and margin',
    note: 'A snapshot of Hyperliquid, Binance, Bybit, OKX, Deribit, dYdX or Alpaca. Tested with simulated accounts.',
    steps: [`${workflow} --position-plan hyperliquid positions > positions.plan.json`], plan: 'positions' },
  { id: 'balances', label: 'Account balances',
    note: 'A snapshot of Coinbase, Kraken, Binance, Bybit, OKX or Alpaca. Tested with simulated accounts.',
    steps: [`${workflow} --position-plan kraken balances > balances.plan.json`], plan: 'balances' },
  { id: 'payments', label: 'Payment lifecycle',
    note: 'Stripe authorizations, captures, refunds and disputes. Use a restricted read key. Tested with simulated events.',
    steps: [`${workflow} --payment-plan stripe > payments.plan.json`], plan: 'payments' },
  { id: 'sql', label: 'Database or warehouse',
    note: 'One SELECT over SQLite, PostgreSQL or DuckDB. Register other drivers in Python. Set LEDGER_DSN locally and use a read-only login.',
    steps: [`${workflow} --check-plan ledger.plan.json`], plan: 'ledger' },
];
const names = new Set(sources.map(s => s.provider));
const input = 'p-2 rounded-md text-xs border border-border-default bg-surface-base';

export const SourceLibrary = memo(function SourceLibrary() {
  const [browsing, setBrowsing] = useState(false);
  const [account, setAccount] = useState(accounts[0]!);
  const [symbol, setSymbol] = useState(account.symbols[0]!);
  const [chain,setChain] = useState('ethereum');
  const [connector, setConnector] = useState(connectors[0]!);
  const [search,setSearch] = useState('');
  const [network,setNetwork] = useState('');
  const filtered = sources.filter(s => [s.provider,s.profile,s.category,s.activity,...Object.keys(s.metrics)]
    .join(' ').replace(/_/g,' ').includes(search.toLowerCase().trim().replace(/_/g,' ')));
  return <>
    <FeedMapping />
    <details className="text-xs">
      <summary className="cursor-pointer font-semibold">Connect an API, stream, database or account snapshot</summary>
      <select className={input + ' my-2'} aria-label="Connector type" value={connector.id}
        onChange={e => setConnector(connectors.find(c => c.id === e.target.value)!)}>
        {connectors.map(c => <option key={c.id} value={c.id}>{c.label}</option>)}
      </select>
      <p className="mb-2">{connector.note}</p>
      {connector.steps.map(step => <code key={step} className="block break-words select-all">{step}</code>)}
      {connector.plan && <code className="block break-words select-all">python examples/mcp/graph_server.py --origin {window.location.origin} --plan {connector.plan}.plan.json</code>}
    </details>
    <details className="text-xs">
      <summary className="cursor-pointer font-semibold">Read blockchain history</summary>
      <p className="my-2">Use your own trusted node. Set WATCH_URL and WATCH_WALLET in the local terminal. A monitored address does not prove ownership.</p>
      <select className={input} aria-label="History network" value={chain} onChange={e => setChain(e.target.value)}>
        {['ethereum','base','arbitrum','optimism','polygon','bitcoin','solana'].map(n =>
          <option key={n} value={n}>{n} · {n === 'bitcoin' ? 'BTC' : n === 'solana' ? 'SOL' : 'USDC'}</option>)}
      </select>
      <p className="my-2">{chain === 'bitcoin' ? 'Latest confirmed page, six confirmations minimum. Net satoshis.' :
        chain === 'solana' ? 'Latest 100 finalized signatures. Net lamports include transaction costs.' :
        'Last 50 finalized blocks. Signed USDC transfers for the monitored address.'}</p>
      <code className="block break-words select-all">python examples/mcp/workflow.py --chain-plan {chain} WATCH &gt; chain.plan.json</code>
      <code className="block break-words select-all">python examples/mcp/graph_server.py --origin {window.location.origin} --plan chain.plan.json</code>
    </details>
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

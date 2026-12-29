import type { GraphNode } from '@aether-app/components/graph/graph-canvas';

export const economicGroups = {
  wallet: { label: 'Wallets', color: '#34d399' },
  payment: { label: 'Rails & cards', color: '#60a5fa' },
  x402: { label: 'x402', color: '#fbbf24' },
  perpetuals: { label: 'Perpetuals', color: '#fb7185' },
  exchange: { label: 'Markets & trading', color: '#c084fc' },
  blockchain: { label: 'Blockchain', color: '#22d3ee' },
  market: { label: 'Market data', color: '#a3e635' },
  defi: { label: 'DeFi', color: '#2dd4bf' },
  other: { label: 'Other feeds', color: '#e879f9' },
  mcp: { label: 'MCP & tools', color: '#f97316' },
} as const;

type Group = keyof typeof economicGroups;

const byKind = new Map<string, Group>([
  ['wallet', 'wallet'], ['walletcluster', 'wallet'],
  ['cardprogram', 'payment'], ['cardissuer', 'payment'], ['cardlinkedflow', 'payment'],
  ['paymentnetwork', 'payment'], ['payment', 'payment'], ['paymentroute', 'payment'],
  ['paymentintent', 'payment'], ['paymentreceipt', 'payment'], ['paymentrequirement', 'payment'],
  ['paymentauthorization', 'payment'], ['settlement', 'payment'], ['settlementevent', 'payment'],
  ['marketvenue', 'exchange'], ['tradingaccount', 'exchange'], ['market', 'exchange'],
  ['tradefillobserved', 'exchange'], ['tradeorderobserved', 'exchange'],
  ['externalbrokerageaccount', 'exchange'], ['positionsnapshotobserved', 'exchange'],
  ['chain', 'blockchain'], ['bridge', 'blockchain'], ['stablecoinasset', 'blockchain'],
  ['stablecoindeployment', 'blockchain'], ['contract', 'blockchain'],
  ['mcpconnection', 'mcp'], ['agenttoolobserved', 'mcp'],
]);

export function economicGroup(node: GraphNode) {
  const kind = node.kind.toLowerCase();
  if (kind.startsWith('x402')) return economicGroups.x402;
  if (['agentactivity', 'resourceproviderobserved'].includes(kind) && node.metadata.kind === 'financial_activity') {
    const { rail, economic_category: category } = node.metadata;
    if (rail === 'perpetuals' || rail === 'x402') return economicGroups[rail];
    if (typeof category === 'string' && Object.prototype.hasOwnProperty.call(economicGroups, category)) {
      return economicGroups[category as Group];
    }
  }
  const group = byKind.get(kind);
  return group ? economicGroups[group] : undefined;
}

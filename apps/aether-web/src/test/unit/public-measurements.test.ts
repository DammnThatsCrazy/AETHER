import { expect, it } from 'vitest';
import { measurementUnit } from '../../features/graph/public-measurements';

const eth = {
  provider:'okx', activity:'ticker', channel:'rest', public_sample:true,
  dimensions:{instrument:'ETH-USDT',currency:'USDT'},
  source:{server:'okx',tool:'ticker',integration:'okx-ticker-v1'},
};

it('labels reviewed public readers while keeping explicit units and receipt contents intact', () => {
  const snapshot = JSON.stringify(eth);
  expect(measurementUnit(eth,'price')).toBe('USDT (reader guide)');
  expect(measurementUnit(eth,'volume_eth')).toBe('ETH (reader guide)');
  expect(measurementUnit({...eth,metric_units:{price:'USD'}},'price')).toBe('USD');
  expect(measurementUnit(eth,'risk')).toBe('');
  expect(JSON.stringify(eth)).toBe(snapshot);
});

it('requires matching public context, channel, reader, activity, version and dimensions', () => {
  for (const change of [
    {public_sample:false}, {provider:'custom'}, {activity:'balance'}, {channel:'import'},
    {source:{...eth.source,tool:'custom'}}, {source:{...eth.source,integration:'okx-ticker-v2'}},
    {dimensions:{...eth.dimensions,currency:'USD'}}, {dimensions:{...eth.dimensions,network:'other'}},
  ]) expect(measurementUnit({...eth,...change},'volume_eth')).toBe('');
});

it('keeps raw rates, asset supply and unconfirmed prediction market units separate in a bridge preview', () => {
  const rates = {provider:'hyperliquid',activity:'funding',channel:'mcp',public_sample:true,
    server_name:'aether-public',tool_name:'aether_funding',integration_id:'hyperliquid-funding-v1',
    dimensions:{instrument:'ETH-PERP',rail:'perpetuals'}};
  expect(measurementUnit(rates,'funding_rate')).toBe('ratio (reader guide)');
  expect(measurementUnit({...rates,tool_name:'aether_okx_funding'},'funding_rate')).toBe('');
  expect(measurementUnit({...rates,provider:'coingecko',activity:'markets',tool_name:'aether_markets',
    integration_id:'coingecko-markets-v1',dimensions:{instrument:'BTC',currency:'USD'}},'circulating_supply'))
    .toBe('BTC (reader guide)');
  expect(measurementUnit({...rates,provider:'polymarket',activity:'market_update',tool_name:'aether_polymarket',
    integration_id:'polymarket-market_update-v1',dimensions:{instrument:'123'}},'volume')).toBe('(unit unconfirmed)');
});

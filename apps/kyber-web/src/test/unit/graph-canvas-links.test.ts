import { describe, expect, it } from 'vitest';
import { toElements } from '@kyber/components/graph/graph-canvas';

describe('toElements', () => {
  it('marks only a link of unknown direction as having none', () => {
    const link = { source: 'a', target: 'b', type: 'linked', metadata: {} };
    const drawn = toElements([], [{ ...link, id: 'e1', undirected: true }, { ...link, id: 'e2' }]);
    expect(drawn.map(e => e.classes)).toEqual(['undirected', undefined]);
  });
});

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

describe('theme colors', () => {
  it('lets a person who chose dark keep it on a computer set to light', () => {
    // The rule for a light computer comes last, so it must leave out a page with a chosen theme.
    // :where() adds no weight, so an app's own `html.light` colors still win.
    const css = readFileSync(resolve(__dirname, 'tokens.css'), 'utf8');
    const selectors = [...css.matchAll(/@media \(prefers-color-scheme: light\) \{\s*([^{]+?)\s*\{/g)].map(rule => rule[1]);
    expect(selectors).toEqual([':root:where(:not(.dark))']);
  });
});

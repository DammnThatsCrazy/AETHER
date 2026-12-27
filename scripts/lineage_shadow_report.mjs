#!/usr/bin/env node
// Offline aggregate report. Prints no input rows, labels, or identifiers.
import { readFileSync } from 'node:fs';
import { evaluate } from './lineage_shadow.mjs';

try {
  const report = evaluate(JSON.parse(readFileSync(0, 'utf8')));
  console.log(JSON.stringify(report, null, 2));
} catch (error) {
  // Syntax and type errors can carry excerpts of the input on some runtimes.
  console.error(error?.constructor === Error ? error.message : 'Invalid shadow input');
  process.exitCode = 1;
}

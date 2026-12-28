#!/usr/bin/env node
// Offline aggregate report. Prints no input rows, labels, or identifiers.
import { readFileSync } from 'node:fs';
import { evaluate } from './lineage_shadow.mjs';
import { reviewOperations } from './fidelity_operations.mjs';

try {
  const input = JSON.parse(readFileSync(0, 'utf8'));
  const report = process.argv[2] === '--operations' ? reviewOperations(input) : evaluate(input);
  console.log(JSON.stringify(report, null, 2));
  if (process.argv[2] === '--operations' &&
      !(report.workers && report.received && report.replicas && report.attribution)) process.exitCode = 2;
} catch (error) {
  // Syntax and type errors can carry excerpts of the input on some runtimes.
  console.error(error?.constructor === Error ? error.message : 'Invalid replay input');
  process.exitCode = 1;
}

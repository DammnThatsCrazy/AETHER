#!/usr/bin/env node
// Offline aggregate report. Prints no input rows, labels, or identifiers.
import { readFileSync } from 'node:fs';
import { evaluate } from './lineage_shadow.mjs';
import { evidenceChecklist, reviewOperations } from './fidelity_operations.mjs';

try {
  const mode = process.argv[2];
  if (process.argv.length > 3 || ![undefined, '--operations', '--evidence', '--gate'].includes(mode)) {
    throw new Error('Choose --operations, --evidence, --gate or no option');
  }
  const input = JSON.parse(readFileSync(0, 'utf8'));
  let report;
  if (mode === '--operations') {
    report = reviewOperations(input);
    if (!(report.workers && report.received && report.replicas && report.attribution)) process.exitCode = 2;
  } else if (mode === '--evidence') {
    const evaluation = input.calibration ? evaluate(input.calibration) : null;
    report = evidenceChecklist(input.operations, evaluation, input.identityEvaluation);
  } else {
    report = evaluate(input);
    if (mode === '--gate' && !report.riskGate) process.exitCode = 2;
  }
  console.log(JSON.stringify(report, null, 2));
} catch (error) {
  // Syntax and type errors can carry excerpts of the input on some runtimes.
  console.error(error?.constructor === Error ? error.message : 'Invalid replay input');
  process.exitCode = 1;
}

/**
 * Each setup step file exports `step = { number, title, where, check, apply }`.
 * - check(context) is read-only and returns { ok, details: string[], blocked? }. `blocked: true`
 *   means an earlier step must be done first, so apply is skipped.
 * - apply(context) makes the change; it must be safe to run again.
 * Running a step file directly runs check, then apply (unless --dry-run), then check again.
 */

import { pathToFileURL } from 'node:url';
import { readCommandLine, report, runScript } from './setup-client.mjs';

export function isRunDirectly(importMetaUrl) {
  return process.argv[1] && importMetaUrl === pathToFileURL(process.argv[1]).href;
}

export function printCheck(step, result) {
  const label = `Step ${step.number}. ${step.title}`;
  (result.ok ? report.ok : report.bad)(label);
  for (const line of result.details ?? []) report.info(line);
}

/**
 * @param {object} step
 * @param {string} usage
 * @param {Record<string, object>} [options] extra parseArgs options
 */
export function runStepFromCommandLine(step, usage, options = {}) {
  runScript(async () => {
    const { projectId, dryRun, values } = readCommandLine({ usage, options });
    const context = { projectId, dryRun, values };

    const before = await step.check(context);
    if (step.readOnly) {
      printCheck(step, before);
      if (!before.ok) process.exit(1);
      return;
    }
    if (before.ok) {
      printCheck(step, before);
      report.ok('Already done. Nothing changed.');
      return;
    }
    if (before.blocked) {
      // An earlier step is not done; applying now would fail with a raw API error.
      printCheck(step, before);
      process.exit(1);
    }
    if (dryRun) {
      printCheck(step, before);
      report.todo('Dry run: nothing changed. Run again without --dry-run to apply.');
      return;
    }
    await step.apply(context);
    const after = await step.check(context);
    printCheck(step, after);
    if (!after.ok) process.exit(1);
  });
}

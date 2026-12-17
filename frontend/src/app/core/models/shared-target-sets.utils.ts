import type {
  RuntimeSharedTargetSets,
  RuntimeSolutionManifestEntry,
  RuntimeStructuredTargetListField,
} from './layer-manifest.model';

const STRUCTURED_TARGET_LIST_FIELDS: readonly RuntimeStructuredTargetListField[] = [
  'ecosystems',
  'strategicEcosystems',
  'ecosystemServices',
  'speciesRepresentation',
  'espRn',
];

/**
 * Replaces a solution's `structuredTargets.targetSetIds` with the lists they name in its batch's
 * `targetSets`. Many solutions share one list (for example 17% for every species), so a published
 * batch stores each list once. Solutions that share a list get the same array; treat it as read-only.
 * Changes and returns `solution`, which must be the caller's own copy. Throws when an ID names no list.
 */
export function expandSharedTargetSets(
  solution: RuntimeSolutionManifestEntry,
  targetSets: RuntimeSharedTargetSets | undefined,
  batchId: string,
): RuntimeSolutionManifestEntry {
  const targets = solution.finderInputs?.structuredTargets;
  const targetSetIds = targets?.targetSetIds;
  if (!targets || !targetSetIds) {
    return solution;
  }

  for (const [field, setId] of Object.entries(targetSetIds)) {
    if (!STRUCTURED_TARGET_LIST_FIELDS.includes(field as RuntimeStructuredTargetListField)) {
      throw new Error(`Catalog batch "${batchId}" names an unknown target field: ${field}`);
    }
    const list = setId ? targetSets?.[setId] : undefined;
    if (!Array.isArray(list)) {
      throw new Error(
        `Catalog batch "${batchId}" solution "${solution.id}" names a missing target set: ${setId}`,
      );
    }
    targets[field as RuntimeStructuredTargetListField] = list;
  }
  delete targets.targetSetIds;
  return solution;
}

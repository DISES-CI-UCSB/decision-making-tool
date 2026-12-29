// Turns a user's shapefile (loose .shp + .prj files, or a .zip) into one custom area of interest.
// Everything runs in the browser: the files are read locally and only the final polygon is sent to the Metrics API.
import Polygon from '@arcgis/core/geometry/Polygon';
import * as generalizeOperator from '@arcgis/core/geometry/operators/generalizeOperator';
import * as unionOperator from '@arcgis/core/geometry/operators/unionOperator';
import type { CustomAoiUpload } from '@core/models';
import { unzip } from 'but-unzip';
import { parseShp } from 'shpjs';

/** The Metrics API rejects polygons with more positions than this (backend DMT_MAX_POLYGON_VERTICES). */
export const MAX_AOI_VERTICES = 5000;
const MAX_INPUT_BYTES = 50 * 1024 * 1024;
// Degrees. 0.032 is about 3.5 km; beyond that the shape would no longer resemble the uploaded one.
const SIMPLIFY_TOLERANCES = [0.0005, 0.001, 0.002, 0.004, 0.008, 0.016, 0.032];

export type ShapefileAoiErrorCode =
  | 'noShp'
  | 'missingPrj'
  | 'badProjection'
  | 'noPolygons'
  | 'tooLarge'
  | 'tooDetailed'
  | 'unreadable';

export class ShapefileAoiError extends Error {
  constructor(readonly code: ShapefileAoiErrorCode) {
    super(code);
  }
}

type Ring = number[][];

interface NamedBytes {
  path: string;
  read: () => Promise<Uint8Array>;
}

export async function readShapefileAoi(files: readonly File[]): Promise<CustomAoiUpload> {
  if (files.reduce((total, file) => total + file.size, 0) > MAX_INPUT_BYTES) {
    throw new ShapefileAoiError('tooLarge');
  }

  try {
    const { polygons, name, assumedLonLat } = await readPolygons(await listEntries(files));
    return { name, assumedLonLat, ...buildAoi(polygons) };
  } catch (error) {
    throw error instanceof ShapefileAoiError ? error : new ShapefileAoiError('unreadable');
  }
}

async function listEntries(files: readonly File[]): Promise<NamedBytes[]> {
  const entries: NamedBytes[] = [];

  for (const file of files) {
    const bytes = async () => new Uint8Array(await file.arrayBuffer());
    if (!file.name.toLowerCase().endsWith('.zip')) {
      entries.push({ path: file.name, read: bytes });
      continue;
    }

    for (const item of unzip(await bytes())) {
      // macOS zips carry a shadow "__MACOSX/._name.shp" next to every real file.
      if (!/(^|\/)(__MACOSX\/|\._)/.test(item.filename)) {
        entries.push({ path: item.filename, read: async () => item.read() });
      }
    }
  }

  return entries;
}

async function readPolygons(
  entries: NamedBytes[],
): Promise<{ polygons: Ring[][]; name: string; assumedLonLat: boolean }> {
  const byPath = new Map(entries.map((entry) => [entry.path.toLowerCase(), entry]));
  const shapes = entries.filter((entry) => entry.path.toLowerCase().endsWith('.shp'));
  if (shapes.length === 0) {
    throw new ShapefileAoiError('noShp');
  }

  const polygons: Ring[][] = [];
  let assumedLonLat = false;

  for (const shape of shapes) {
    const prjEntry = byPath.get(`${shape.path.slice(0, -4).toLowerCase()}.prj`);
    const prj = prjEntry ? new TextDecoder().decode(await prjEntry.read()) : undefined;
    const layerPolygons: Ring[][] = [];

    // shpjs reprojects to WGS84 using the .prj text and groups holes with their outer rings.
    for (const geometry of parseShp(await shape.read(), prj)) {
      if (geometry?.type === 'Polygon') {
        layerPolygons.push(geometry.coordinates);
      } else if (geometry?.type === 'MultiPolygon') {
        layerPolygons.push(...geometry.coordinates);
      }
    }

    // Metres left unprojected (no .prj, or one shpjs could not parse) fall far outside these bounds.
    const isLonLat = layerPolygons.every((rings) =>
      rings.every((ring) => ring.every(([x, y]) => Math.abs(x) <= 180 && Math.abs(y) <= 90)),
    );
    if (!isLonLat) {
      throw new ShapefileAoiError(prj ? 'badProjection' : 'missingPrj');
    }

    assumedLonLat ||= !prj;
    polygons.push(...layerPolygons);
  }

  if (polygons.length === 0) {
    throw new ShapefileAoiError('noPolygons');
  }

  const name = shapes[0].path.split('/').pop()!.slice(0, -4);
  return { polygons, name, assumedLonLat };
}

/** Merges the polygons into one and simplifies it until the Metrics API will accept it. */
function buildAoi(polygons: Ring[][]): Pick<CustomAoiUpload, 'geometry' | 'rings' | 'simplified'> {
  // ArcGIS reads clockwise rings as outers and counter-clockwise rings as holes.
  const merged = unionOperator.executeMany(
    polygons.map(
      (rings) =>
        new Polygon({
          rings: rings.map((ring, index) => orient(ring, index === 0)),
          spatialReference: { wkid: 4326 },
        }),
    ),
  ) as Polygon;

  let rings = usableRings(merged);
  let simplified = false;

  for (const tolerance of SIMPLIFY_TOLERANCES) {
    if (countPositions(rings) <= MAX_AOI_VERTICES) {
      break;
    }
    rings = usableRings(
      generalizeOperator.execute(merged, tolerance, { removeDegenerateParts: true }) as Polygon,
    );
    simplified = true;
  }

  if (rings.length === 0) {
    throw new ShapefileAoiError('noPolygons');
  }
  if (countPositions(rings) > MAX_AOI_VERTICES) {
    throw new ShapefileAoiError('tooDetailed');
  }

  return { geometry: toGeoJson(rings), rings, simplified };
}

function usableRings(polygon: Polygon | null): Ring[] {
  return (polygon?.rings ?? []).filter((ring) => ring.length >= 4 && signedArea(ring) !== 0);
}

function countPositions(rings: Ring[]): number {
  return rings.reduce((total, ring) => total + ring.length, 0);
}

/** Positive for a counter-clockwise ring. */
function signedArea(ring: Ring): number {
  let twiceArea = 0;
  for (let index = 1; index < ring.length; index += 1) {
    twiceArea += ring[index - 1][0] * ring[index][1] - ring[index][0] * ring[index - 1][1];
  }
  return twiceArea / 2;
}

/** 2D copy of the ring, closed, wound clockwise for an outer ring and counter-clockwise for a hole. */
function orient(ring: Ring, isOuter: boolean): Ring {
  const copy = ring.map(([x, y]) => [x, y]);
  const [first, last] = [copy[0], copy[copy.length - 1]];
  if (first[0] !== last[0] || first[1] !== last[1]) {
    copy.push([...first]);
  }
  return signedArea(copy) < 0 === isOuter ? copy : copy.reverse();
}

/** Attaches every hole to the smallest outer ring around it, so holes stay holes in the GeoJSON. */
function toGeoJson(rings: Ring[]): CustomAoiUpload['geometry'] {
  const outers = rings
    .filter((ring) => signedArea(ring) < 0)
    .sort((a, b) => Math.abs(signedArea(a)) - Math.abs(signedArea(b)))
    .map((ring) => ({ ring, holes: [] as Ring[] }));

  for (const hole of rings.filter((ring) => signedArea(ring) > 0)) {
    // A few vertices vote, because a hole may touch its outer ring at a single point.
    const samples = hole.filter((_, index) => index % Math.ceil(hole.length / 5) === 0);
    outers
      .find(
        ({ ring }) => samples.filter((point) => isInside(point, ring)).length > samples.length / 2,
      )
      ?.holes.push(hole);
  }

  const coordinates = outers.map(({ ring, holes }) => [ring, ...holes]);
  return coordinates.length === 1
    ? { type: 'Polygon', coordinates: coordinates[0] }
    : { type: 'MultiPolygon', coordinates };
}

function isInside([x, y]: number[], ring: Ring): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

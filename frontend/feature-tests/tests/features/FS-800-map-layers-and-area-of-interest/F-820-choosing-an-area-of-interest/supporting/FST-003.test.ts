import { expect, test } from 'vitest';
import {
  circleRing,
  pointShp,
  polygonShp,
  squareRing,
  storedZip,
  wgs84Prj,
} from '../../../../support/shapefiles/shapefile-bytes.ts';
import {
  MAX_AOI_VERTICES,
  readShapefileAoi,
  ShapefileAoiError,
} from '../../../../../../src/app/features/map/utils/shapefile-aoi.ts';

const file = (name: string, data: Buffer | string) => new File([new Uint8Array(Buffer.from(data))], name);

/** The error code the reader rejects with, or null when it accepts the files. */
async function rejection(files: File[]): Promise<string | null> {
  try {
    await readShapefileAoi(files);
    return null;
  } catch (error) {
    expect(error).toBeInstanceOf(ShapefileAoiError);
    return (error as ShapefileAoiError).code;
  }
}

const polygon = polygonShp([[squareRing(-72.5, 1.0, 0.2)]]);

test('The shapefile reader accepts loose or zipped files, merges polygons, simplifies detailed shapes, and refuses files it cannot use.', async () => {
  // Loose .shp + .prj, then the same two files zipped, give the same area and take their name from the .shp.
  const loose = await readShapefileAoi([file('zona.shp', polygon), file('zona.prj', wgs84Prj)]);
  expect(loose.name).toBe('zona');
  expect(loose.simplified).toBe(false);
  expect(loose.assumedLonLat).toBe(false);
  const zipped = await readShapefileAoi([
    file('zona.zip', storedZip([
      { name: 'zona.shp', data: polygon },
      { name: 'zona.prj', data: Buffer.from(wgs84Prj) },
      { name: '__MACOSX/._zona.shp', data: Buffer.from('not a shapefile') },
    ])),
  ]);
  expect(zipped.rings).toEqual(loose.rings);

  // Without a .prj, positions that fit longitude/latitude are used and the user is told; metres are refused.
  const noPrj = await readShapefileAoi([file('zona.shp', polygon)]);
  expect(noPrj.assumedLonLat).toBe(true);
  expect(await rejection([file('metros.shp', polygonShp([[squareRing(1_000_000, 1_100_000, 5_000)]]))])).toBe('missingPrj');

  // Other things a user can pick by mistake.
  expect(await rejection([file('zona.prj', wgs84Prj)])).toBe('noShp');
  expect(await rejection([file('puntos.shp', pointShp([[-72.5, 1]])), file('puntos.prj', wgs84Prj)])).toBe('noPolygons');
  expect(await rejection([file('roto.shp', Buffer.from('this is not a shapefile at all')), file('roto.prj', wgs84Prj)])).toBe('unreadable');

  const merged = await readShapefileAoi([
    file('dos.shp', polygonShp([[squareRing(-72.5, 1.0, 0.2)], [squareRing(-72.1, 1.0, 0.2)]])),
    file('dos.prj', wgs84Prj),
  ]);
  expect(merged.rings.length, 'two separate squares stay two rings of one area').toBe(2);

  const detailed = await readShapefileAoi([
    file('detalle.shp', polygonShp([[circleRing(-72.5, 1.0, 0.5, 40_000)]])),
    file('detalle.prj', wgs84Prj),
  ]);
  expect(detailed.simplified).toBe(true);
  expect(detailed.rings.flat().length).toBeLessThanOrEqual(MAX_AOI_VERTICES);
  expect(detailed.rings.flat().length, 'the shape keeps most of its outline').toBeGreaterThan(100);
});

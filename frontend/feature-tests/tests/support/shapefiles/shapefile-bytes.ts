/**
 * Builds tiny shapefiles in memory for tests of the shapefile upload (F-820), so no binary fixtures are committed.
 * Only what the tests need: polygon and point .shp files, a WGS 84 .prj, and an uncompressed .zip.
 */

export type Position = [x: number, y: number];

/** The .prj text of plain longitude/latitude coordinates (WGS 84), as GIS programs write it. */
export const wgs84Prj =
  'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]';

function bounds(positions: Position[]) {
  const xs = positions.map((p) => p[0]);
  const ys = positions.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** Wraps record contents in the .shp file header (code 9994, version 1000) and one record header per record. */
function shpFile(shapeType: number, allPositions: Position[], contents: Buffer[]): Buffer {
  const records = contents.map((content, index) => {
    const header = Buffer.alloc(8);
    header.writeInt32BE(index + 1, 0);
    header.writeInt32BE(content.length / 2, 4);
    return Buffer.concat([header, content]);
  });
  const body = Buffer.concat(records);
  const header = Buffer.alloc(100);
  header.writeInt32BE(9994, 0);
  header.writeInt32BE((100 + body.length) / 2, 24);
  header.writeInt32LE(1000, 28);
  header.writeInt32LE(shapeType, 32);
  bounds(allPositions).forEach((value, index) => header.writeDoubleLE(value, 36 + index * 8));
  return Buffer.concat([header, body]);
}

/** One polygon record. Each ring must close (first position equals last); outer rings run clockwise, holes counter-clockwise. */
function polygonRecord(rings: Position[][]): Buffer {
  const positions = rings.flat();
  const content = Buffer.alloc(44 + rings.length * 4 + positions.length * 16);
  content.writeInt32LE(5, 0);
  bounds(positions).forEach((value, index) => content.writeDoubleLE(value, 4 + index * 8));
  content.writeInt32LE(rings.length, 36);
  content.writeInt32LE(positions.length, 40);
  let start = 0;
  rings.forEach((ring, index) => {
    content.writeInt32LE(start, 44 + index * 4);
    start += ring.length;
  });
  const first = 44 + rings.length * 4;
  positions.forEach(([x, y], index) => {
    content.writeDoubleLE(x, first + index * 16);
    content.writeDoubleLE(y, first + index * 16 + 8);
  });
  return content;
}

/** A polygon .shp with one record per entry; each entry lists that polygon's rings. */
export function polygonShp(polygons: Position[][][]): Buffer {
  return shpFile(5, polygons.flat(2), polygons.map(polygonRecord));
}

/** A point .shp, for the case where the user uploads the wrong kind of shapefile. */
export function pointShp(points: Position[]): Buffer {
  const contents = points.map(([x, y]) => {
    const content = Buffer.alloc(20);
    content.writeInt32LE(1, 0);
    content.writeDoubleLE(x, 4);
    content.writeDoubleLE(y, 12);
    return content;
  });
  return shpFile(1, points, contents);
}

/** A closed clockwise square ring (the outer-ring direction shapefiles use) from its lower-left corner. */
export function squareRing(west: number, south: number, size: number): Position[] {
  return [
    [west, south],
    [west, south + size],
    [west + size, south + size],
    [west + size, south],
    [west, south],
  ];
}

/** A closed clockwise ring with `corners` positions around a circle, to make a shape with many vertices. */
export function circleRing(centerX: number, centerY: number, radius: number, corners: number): Position[] {
  const ring: Position[] = [];
  for (let i = 0; i < corners; i++) {
    const angle = -(i / corners) * 2 * Math.PI;
    ring.push([centerX + radius * Math.cos(angle), centerY + radius * Math.sin(angle)]);
  }
  ring.push(ring[0]);
  return ring;
}

const crcTable = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(bytes: Buffer): number {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = crcTable[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

/** A .zip with every entry stored without compression. */
export function storedZip(entries: { name: string; data: Buffer }[]): Buffer {
  const parts: Buffer[] = [];
  const directory: Buffer[] = [];
  let offset = 0;
  for (const { name, data } of entries) {
    const fileName = Buffer.from(name);
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(fileName.length, 26);
    parts.push(local, fileName, data);

    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(fileName.length, 28);
    central.writeUInt32LE(offset, 42);
    directory.push(central, fileName);
    offset += 30 + fileName.length + data.length;
  }
  const centralDirectory = Buffer.concat(directory);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(centralDirectory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...parts, centralDirectory, end]);
}

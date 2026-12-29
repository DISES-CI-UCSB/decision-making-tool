// shpjs ships no types, and @types/shpjs still describes version 3.
declare module 'shpjs' {
  /** Geometries from a .shp file, reprojected to WGS84 when the .prj text can be parsed. */
  export function parseShp(shp: Uint8Array, prj?: string): (import('geojson').Geometry | null)[];
}

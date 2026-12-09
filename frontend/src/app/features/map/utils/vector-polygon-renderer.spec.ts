import { buildVectorPolygonRenderer, type VectorPolygonAppearance } from './vector-polygon-renderer';

const base: VectorPolygonAppearance = {
  fillRgb: [22, 101, 52],
  fillStyle: 'solid',
  fillDensity: 3,
  borderRgb: [20, 83, 45],
  borderStyle: 'solid',
  borderWidth: 2,
  solidFillAlpha: 0.35,
};

interface PolygonSymbol {
  type: string;
  width: number;
  height: number;
  url: string;
  outline: Record<string, unknown>;
}

function symbolOf(appearance: VectorPolygonAppearance): PolygonSymbol {
  return buildVectorPolygonRenderer(appearance)['symbol'] as PolygonSymbol;
}

function decodedPattern(symbol: PolygonSymbol): string {
  return decodeURIComponent(String(symbol.url).replace('data:image/svg+xml,', ''));
}

describe('buildVectorPolygonRenderer', () => {
  it('paints a solid fill with the caller-chosen alpha and a plain outline', () => {
    expect(buildVectorPolygonRenderer(base)).toEqual({
      type: 'simple',
      symbol: {
        type: 'simple-fill',
        style: 'solid',
        color: [22, 101, 52, 0.35],
        outline: { color: [20, 83, 45, 1], width: 2 },
      },
    });
  });

  it.each([
    ['hatch', 'stroke-width="2"'],
    ['mesh', 'stroke-width="1.5"'],
  ] as const)('draws a %s fill as a tiled line pattern in the fill color', (fillStyle, stroke) => {
    const symbol = symbolOf({ ...base, fillStyle });
    expect(symbol.type).toBe('picture-fill');
    expect(symbol.width).toBe(12);
    expect(symbol.height).toBe(12);
    const svg = decodedPattern(symbol);
    expect(svg).toContain('stroke="rgb(22, 101, 52)"');
    expect(svg).toContain(stroke);
    expect(svg.match(/<line /g)?.length).toBe(fillStyle === 'mesh' ? 2 : 1);
  });

  it('draws a dots fill as circles in the fill color', () => {
    const svg = decodedPattern(symbolOf({ ...base, fillStyle: 'dots' }));
    expect(svg.match(/<circle /g)?.length).toBe(2);
    expect(svg).toContain('fill="rgb(22, 101, 52)"');
  });

  it('packs the pattern tighter and makes it stronger as density rises', () => {
    const sparse = symbolOf({ ...base, fillStyle: 'hatch', fillDensity: 1 });
    const dense = symbolOf({ ...base, fillStyle: 'hatch', fillDensity: 5 });
    expect(sparse.width).toBeGreaterThan(dense.width);
    const opacity = (symbol: PolygonSymbol) =>
      Number(/stroke-opacity="([\d.]+)"/.exec(decodedPattern(symbol))?.[1]);
    expect(opacity(dense)).toBeGreaterThan(opacity(sparse));
  });

  it('keeps the density inside its 1 to 5 range', () => {
    expect(symbolOf({ ...base, fillStyle: 'hatch', fillDensity: 99 }).width).toBe(8);
    expect(symbolOf({ ...base, fillStyle: 'hatch', fillDensity: -4 }).width).toBe(16);
  });

  it.each([
    ['dashed', 'long-dash'],
    ['dotted', 'dot'],
  ] as const)('draws a %s border with the matching ArcGIS outline style', (borderStyle, arcgis) => {
    expect(symbolOf({ ...base, borderStyle }).outline).toEqual({
      color: [20, 83, 45, 1],
      width: 2,
      style: arcgis,
    });
  });

  it('removes the border completely when the border style is none', () => {
    expect(symbolOf({ ...base, borderStyle: 'none' }).outline).toMatchObject({
      width: 0,
      style: 'none',
    });
  });

  it('applies the border to pattern fills too', () => {
    expect(symbolOf({ ...base, fillStyle: 'mesh', borderStyle: 'dashed' }).outline).toMatchObject({
      width: 2,
      style: 'long-dash',
    });
  });
});

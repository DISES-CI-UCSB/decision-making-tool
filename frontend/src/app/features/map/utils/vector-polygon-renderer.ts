/**
 * Polygon renderer shared by every GeoJSON layer whose fill and border the user can style
 * (fill pattern, pattern density, border style and width). Pure data in, ArcGIS renderer JSON out.
 */
export type VectorPolygonFillStyle = 'solid' | 'hatch' | 'mesh' | 'dots';
export type VectorPolygonBorderStyle = 'none' | 'solid' | 'dashed' | 'dotted';

type Rgb = readonly [number, number, number];

export interface VectorPolygonAppearance {
  fillRgb: Rgb;
  fillStyle: VectorPolygonFillStyle;
  fillDensity: number;
  borderRgb: Rgb;
  borderStyle: VectorPolygonBorderStyle;
  borderWidth: number;
  /** Alpha of a solid fill. Pattern fills derive their alpha from the density instead. */
  solidFillAlpha: number;
}

export function buildVectorPolygonRenderer(appearance: VectorPolygonAppearance): Record<string, unknown> {
  const [r, g, b] = appearance.fillRgb;
  const outline: Record<string, unknown> = {
    color: [...appearance.borderRgb, 1],
    width: appearance.borderStyle === 'none' ? 0 : appearance.borderWidth,
  };
  const outlineStyle = toArcGisOutlineStyle(appearance.borderStyle);
  if (outlineStyle !== 'solid') {
    outline['style'] = outlineStyle;
  }

  if (appearance.fillStyle !== 'solid') {
    const patternSize = toFillPatternSize(appearance.fillDensity);
    return {
      type: 'simple',
      symbol: {
        type: 'picture-fill',
        url: buildFillPatternUrl({
          fillStyle: appearance.fillStyle,
          r,
          g,
          b,
          alpha: toPatternFillAlpha(appearance.fillDensity),
          patternSize,
        }),
        width: patternSize,
        height: patternSize,
        outline,
      },
    };
  }

  return {
    type: 'simple',
    symbol: {
      type: 'simple-fill',
      style: 'solid',
      color: [r, g, b, appearance.solidFillAlpha],
      outline,
    },
  };
}

function clampDensity(fillDensity: number): number {
  return Math.max(1, Math.min(5, Math.round(fillDensity)));
}

function toFillPatternSize(fillDensity: number): number {
  return 18 - clampDensity(fillDensity) * 2;
}

/** Pattern opacity reinforces the density change from the SVG tile spacing. */
function toPatternFillAlpha(fillDensity: number): number {
  return 0.35 + clampDensity(fillDensity) * 0.13;
}

function toArcGisOutlineStyle(
  borderStyle: VectorPolygonBorderStyle,
): 'none' | 'solid' | 'long-dash' | 'dot' {
  if (borderStyle === 'none') {
    return 'none';
  }
  if (borderStyle === 'dashed') {
    return 'long-dash';
  }
  if (borderStyle === 'dotted') {
    return 'dot';
  }
  return 'solid';
}

function buildFillPatternUrl(input: {
  fillStyle: Exclude<VectorPolygonFillStyle, 'solid'>;
  r: number;
  g: number;
  b: number;
  alpha: number;
  patternSize: number;
}): string {
  const opacity = input.alpha.toFixed(2);
  const svg =
    input.fillStyle === 'dots'
      ? buildDotFillPatternSvg(input, opacity)
      : buildLineFillPatternSvg({ ...input, fillStyle: input.fillStyle }, opacity);
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function buildDotFillPatternSvg(
  input: { r: number; g: number; b: number; patternSize: number },
  opacity: string,
): string {
  const dotRadius = 1.25;
  const firstDot = 2;
  const secondDot = input.patternSize / 2 + 2;
  return `
      <svg xmlns="http://www.w3.org/2000/svg" width="${input.patternSize}" height="${input.patternSize}" viewBox="0 0 ${input.patternSize} ${input.patternSize}">
        <circle cx="${firstDot}" cy="${firstDot}" r="${dotRadius}" fill="rgb(${input.r}, ${input.g}, ${input.b})" fill-opacity="${opacity}"/>
        <circle cx="${secondDot}" cy="${secondDot}" r="${dotRadius}" fill="rgb(${input.r}, ${input.g}, ${input.b})" fill-opacity="${opacity}"/>
      </svg>
    `;
}

function buildLineFillPatternSvg(
  input: { fillStyle: 'hatch' | 'mesh'; r: number; g: number; b: number; patternSize: number },
  opacity: string,
): string {
  const line = `stroke="rgb(${input.r}, ${input.g}, ${input.b})" stroke-opacity="${opacity}" stroke-width="${input.fillStyle === 'hatch' ? 2 : 1.5}"`;
  const hatchLine = `<line x1="0" y1="0" x2="${input.patternSize}" y2="${input.patternSize}" ${line}/>`;
  const meshLine = `<line x1="0" y1="${input.patternSize}" x2="${input.patternSize}" y2="0" ${line}/>`;
  return `
      <svg xmlns="http://www.w3.org/2000/svg" width="${input.patternSize}" height="${input.patternSize}" viewBox="0 0 ${input.patternSize} ${input.patternSize}">
        ${hatchLine}
        ${input.fillStyle === 'mesh' ? meshLine : ''}
      </svg>
    `;
}

// Pure chart math helpers — port of dashboard.py SVG utilities.

export const SVG_NS = 'http://www.w3.org/2000/svg';

// Port niceCeil (1403-1407) — round up to nice axis value
export function niceCeil(v: number, steps = 3): number {
  if (v <= 0) return steps;
  const mag = Math.pow(10, Math.floor(Math.log10(v)));
  const norm = v / mag;
  let nice = 10;
  if (norm <= 1) nice = 1;
  else if (norm <= 2) nice = 2;
  else if (norm <= 5) nice = 5;
  return nice * mag;
}

// Port fmtAxisTokens (1409-1417) — compact axis label
export function fmtAxisTokens(v: number): string {
  if (v < 1000) return String(Math.round(v));
  if (v < 1000000) return (v / 1000).toFixed(v < 10000 ? 1 : 0) + 'K';
  if (v < 1000000000) return (v / 1000000).toFixed(1) + 'M';
  return (v / 1000000000).toFixed(1) + 'B';
}

// Port monotonePath — Catmull-Rom to Bezier conversion for smooth curves
export function monotonePath(pts: [number, number][]): string {
  if (pts.length < 2) return '';
  let d = `M ${pts[0][0].toFixed(2)} ${pts[0][1].toFixed(2)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(pts.length - 1, i + 2)];
    const cp1x = p1[0] + (p2[0] - p0[0]) / 6;
    const cp1y = p1[1] + (p2[1] - p0[1]) / 6;
    const cp2x = p2[0] - (p3[0] - p1[0]) / 6;
    const cp2y = p2[1] - (p3[1] - p1[1]) / 6;
    d += ` C ${cp1x.toFixed(2)} ${cp1y.toFixed(2)}, ${cp2x.toFixed(2)} ${cp2y.toFixed(2)}, ${p2[0].toFixed(2)} ${p2[1].toFixed(2)}`;
  }
  return d;
}

// Port areaPath — close path at baseline for fill
export function areaPath(pts: [number, number][], baselineY: number): string {
  if (pts.length < 2) return '';
  const line = monotonePath(pts);
  const last = pts[pts.length - 1];
  const first = pts[0];
  return `${line} L ${last[0].toFixed(2)} ${baselineY} L ${first[0].toFixed(2)} ${baselineY} Z`;
}

/**
 * Chart drawing tools (frontend-only).
 *
 * A drawing is stored as plain data (times + prices) and converted into the
 * same generic Visual primitives the backend indicators use, so the renderer
 * needs no special case.  Nothing here touches trading logic or the backend.
 */
import type { InstrumentInfo, Visual } from '@/types';

export type ToolKind = 'fib' | 'trend' | 'rect' | 'hline' | 'vline' | 'ruler';

export interface Drawing {
  id: string;
  kind: ToolKind;
  /** anchor points in (time, price); hline/vline use the first one only */
  t1: number;
  p1: number;
  t2?: number;
  p2?: number;
  color?: string;
  label?: string;
}

export const FIB_LEVELS: { level: number; color: string }[] = [
  { level: 0, color: '#9aa4b2' },
  { level: 0.236, color: '#ef4444' },
  { level: 0.382, color: '#f59e0b' },
  { level: 0.5, color: '#eab308' },
  { level: 0.618, color: '#22c55e' },
  { level: 0.705, color: '#0ea5e9' },
  { level: 0.786, color: '#3b82f6' },
  { level: 0.886, color: '#8b5cf6' },
  { level: 1, color: '#9aa4b2' },
  { level: 1.272, color: '#a78bfa' },
  { level: 1.618, color: '#a78bfa' },
];

export const TOOL_LABELS: Record<ToolKind, string> = {
  fib: 'Fibonacci retracement',
  trend: 'Trend line',
  rect: 'Rectangle',
  hline: 'Horizontal line',
  vline: 'Vertical line',
  ruler: 'Measure (ticks / points / $ per contract)',
};

export const TOOL_ORDER: ToolKind[] = ['fib', 'trend', 'rect', 'hline', 'vline', 'ruler'];

/** number of clicks a tool needs before it produces a drawing */
export function clicksNeeded(kind: ToolKind): number {
  return kind === 'hline' || kind === 'vline' ? 1 : 2;
}

let seq = 0;
export function drawingId(kind: ToolKind): string {
  seq += 1;
  return `draw-${kind}-${Date.now().toString(36)}-${seq}`;
}

export interface Spec {
  tickSize: number;
  tickValue: number;
  pointValue: number;
  feePerContract?: number;
}

export function specFrom(info?: InstrumentInfo | null): Spec {
  return {
    tickSize: info?.tickSize && info.tickSize > 0 ? info.tickSize : 0.25,
    tickValue: info?.tickValue ?? 0.5,
    pointValue: info?.pointValue ?? info?.tickValue ?? 0.5,
    feePerContract: info?.feePerContract,
  };
}

export interface Measure {
  points: number;
  ticks: number;
  dollarsPerContract: number;
  netPerContract: number;
  seconds: number;
}

/** measurement between two anchors for the current instrument */
export function measure(a: { t: number; p: number }, b: { t: number; p: number }, spec: Spec): Measure {
  const points = Math.abs(b.p - a.p);
  const ticks = spec.tickSize > 0 ? points / spec.tickSize : 0;
  const dollarsPerContract = points * spec.pointValue;
  return {
    points,
    ticks,
    dollarsPerContract,
    netPerContract: dollarsPerContract - (spec.feePerContract ?? 0),
    seconds: Math.abs(b.t - a.t),
  };
}

function fmtDuration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m}m ${Math.round(seconds % 60)}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function measureText(m: Measure, spec: Spec): string {
  return (
    `${m.points.toFixed(2)} pts · ${Math.round(m.ticks)} ticks · ` +
    `$${m.dollarsPerContract.toFixed(2)} / 1 contract` +
    (spec.feePerContract ? ` (net $${m.netPerContract.toFixed(2)})` : '') +
    ` · ${fmtDuration(m.seconds)}`
  );
}

/** Convert one drawing into backend-style visual primitives. */
export function drawingToVisuals(d: Drawing, spec: Spec = specFrom(null)): Visual[] {
  const out: Visual[] = [];
  const base = { indicatorId: 'drawing', instrument: d.id };
  const color = d.color;

  if (d.kind === 'hline') {
    out.push({
      ...base,
      id: `${d.id}-h`,
      type: 'horizontalLine',
      price: d.p1,
      startTime: d.t1,
      extendRight: true,
      label: d.label ?? d.p1.toFixed(2),
      style: { color: color ?? '#38bdf8', lineWidth: 1, opacity: 0.9 },
    } as Visual);
    return out;
  }

  if (d.kind === 'vline') {
    out.push({
      ...base,
      id: `${d.id}-v`,
      type: 'verticalLine',
      time: d.t1,
      style: { color: color ?? '#38bdf8', lineWidth: 1, lineStyle: 2 },
    } as Visual);
    return out;
  }

  const t2 = d.t2 ?? d.t1;
  const p2 = d.p2 ?? d.p1;

  if (d.kind === 'trend') {
    out.push({
      ...base,
      id: `${d.id}-t`,
      type: 'trendLine',
      startTime: d.t1,
      endTime: t2,
      startPrice: d.p1,
      endPrice: p2,
      style: { color: color ?? '#38bdf8', lineWidth: 1 },
    } as Visual);
    return out;
  }

  if (d.kind === 'rect') {
    out.push({
      ...base,
      id: `${d.id}-r`,
      type: 'rectangle',
      startTime: d.t1,
      endTime: t2,
      top: Math.max(d.p1, p2),
      bottom: Math.min(d.p1, p2),
      style: {
        fillColor: 'rgba(56,189,248,0.10)',
        borderColor: color ?? '#38bdf8',
        borderWidth: 1,
      },
    } as Visual);
    return out;
  }

  if (d.kind === 'ruler') {
    const m = measure({ t: d.t1, p: d.p1 }, { t: t2, p: p2 }, spec);
    const up = p2 >= d.p1;
    const col = up ? '#3ddc97' : '#f23645';
    out.push({
      ...base,
      id: `${d.id}-box`,
      type: 'rectangle',
      startTime: Math.min(d.t1, t2),
      endTime: Math.max(d.t1, t2),
      top: Math.max(d.p1, p2),
      bottom: Math.min(d.p1, p2),
      style: { fillColor: up ? 'rgba(61,220,151,0.12)' : 'rgba(242,54,69,0.12)', borderColor: col, borderWidth: 1 },
    } as Visual);
    out.push({
      ...base,
      id: `${d.id}-leg`,
      type: 'trendLine',
      startTime: d.t1,
      endTime: t2,
      startPrice: d.p1,
      endPrice: p2,
      style: { color: col, lineWidth: 1 },
    } as Visual);
    out.push({
      ...base,
      id: `${d.id}-text`,
      type: 'label',
      startTime: Math.min(d.t1, t2),
      price: Math.max(d.p1, p2),
      text: measureText(m, spec),
      style: { color: '#e8eef7', backgroundColor: 'rgba(10,13,18,0.9)', fontSize: 11 },
    } as Visual);
    return out;
  }

  // fibonacci retracement: level 0 at the second point, level 1 at the first
  const lo = Math.min(d.p1, p2);
  const hi = Math.max(d.p1, p2);
  out.push({
    ...base,
    id: `${d.id}-zone`,
    type: 'rectangle',
    startTime: Math.min(d.t1, t2),
    endTime: Math.max(d.t1, t2),
    top: hi,
    bottom: lo,
    style: { fillColor: 'rgba(139,124,246,0.07)' },
  } as Visual);
  out.push({
    ...base,
    id: `${d.id}-leg`,
    type: 'trendLine',
    startTime: d.t1,
    endTime: t2,
    startPrice: d.p1,
    endPrice: p2,
    style: { color: 'rgba(148,163,184,0.6)', lineWidth: 1, lineStyle: 2 },
  } as Visual);

  const span = Math.abs(p2 - d.p1);
  for (const { level, color: c } of FIB_LEVELS) {
    const price = p2 + (d.p1 - p2) * level;
    if (!Number.isFinite(price)) continue;
    out.push({
      ...base,
      id: `${d.id}-f${level}`,
      type: 'horizontalLine',
      price,
      startTime: Math.min(d.t1, t2),
      endTime: Math.max(d.t1, t2),
      label: `${level.toFixed(3).replace(/0+$/, '').replace(/\.$/, '')} — ${price.toFixed(2)}`,
      // on a zoomed-out chart only the key levels keep their text label
      alwaysLabel: level === 0 || level === 0.5 || level === 0.618 || level === 1,
      style: {
        color: c,
        lineWidth: level === 0.5 || level === 0.618 ? 2 : 1,
        lineStyle: level > 1 ? 2 : 0,
        opacity: span > 0 ? 0.95 : 0.5,
      },
    } as Visual);
  }
  return out;
}

export function drawingsToVisuals(drawings: Drawing[], spec?: Spec): Visual[] {
  return drawings.flatMap((d) => drawingToVisuals(d, spec));
}

/** Short human summary of a drawing, for the tools list. */
export function describeDrawing(d: Drawing, spec: Spec = specFrom(null)): string {
  const p = d.p1.toFixed(2);
  if (d.kind === 'hline') return `H-line @ ${p}`;
  if (d.kind === 'vline') return 'V-line';
  const p2 = (d.p2 ?? d.p1).toFixed(2);
  if (d.kind === 'fib') return `Fib ${p} → ${p2}`;
  if (d.kind === 'trend') return `Trend ${p} → ${p2}`;
  if (d.kind === 'ruler') {
    const m = measure({ t: d.t1, p: d.p1 }, { t: d.t2 ?? d.t1, p: d.p2 ?? d.p1 }, spec);
    return `${Math.round(m.ticks)} ticks · $${m.dollarsPerContract.toFixed(2)}`;
  }
  return `Box ${p}–${p2}`;
}

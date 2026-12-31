/**
 * Generic renderer for the backend visual protocol.
 *
 * The chart knows nothing about indicators: it receives a flat list of
 * primitives (rectangle, sessionBox, horizontalLine, trendLine, label, marker,
 * arrow, circle, polyline, indicatorSeries, riskRewardBox, candleColor) and
 * draws them.  A new Python indicator therefore needs no new TypeScript code.
 */
import type {
  IChartApi,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  Logical,
  Time,
} from 'lightweight-charts';
import type { Candle, CandleColor, Visual } from '@/types';

type AnyView = {
  zOrder: () => 'bottom' | 'normal' | 'top';
  renderer: () => IPrimitivePaneRenderer;
};

// ── coordinate helpers ────────────────────────────────────────────────────
function lastIndexLE(times: number[], t: number): number {
  let lo = 0;
  let hi = times.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= t) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return ans;
}

export class Coordinates {
  constructor(
    public chart: IChartApi,
    public series: ISeriesApi<'Candlestick'>,
    public times: number[],
    public barSeconds: number,
  ) {}

  x(time: number): number | null {
    const ts = this.chart.timeScale();
    const idx = lastIndexLE(this.times, time);
    if (idx < 0) return null;
    if (idx >= this.times.length - 1) {
      const x = ts.timeToCoordinate(this.times[idx] as Time);
      if (x === null) return null;
      const spacing = ts.options().barSpacing || 6;
      const step = this.barSeconds > 0 ? this.barSeconds : 1;
      return x + ((time - this.times[idx]) / step) * spacing;
    }
    const t0 = this.times[idx];
    const t1 = this.times[idx + 1];
    const frac = t1 === t0 ? 0 : (time - t0) / (t1 - t0);
    const x0 = ts.timeToCoordinate(t0 as Time) ?? ts.logicalToCoordinate(idx as Logical);
    const x1 = ts.timeToCoordinate(t1 as Time) ?? ts.logicalToCoordinate((idx + 1) as Logical);
    if (x0 === null || x1 === null) return null;
    return x0 + (x1 - x0) * frac;
  }

  y(price: number): number | null {
    const y = this.series.priceToCoordinate(price);
    return y === null ? null : y;
  }

  right(): number {
    return this.chart.timeScale().width();
  }
}

// ── style helpers ─────────────────────────────────────────────────────────
function dashFor(style: number | undefined): number[] {
  switch (style) {
    case 1:
      return [4, 4];
    case 2:
      return [8, 4];
    case 3:
      return [1, 3];
    default:
      return [];
  }
}

interface DrawEnv {
  ctx: CanvasRenderingContext2D;
  width: number;
  height: number;
  coords: Coordinates;
  now: number | null;
  /** true when bars are so thin that text would be unreadable */
  dense: boolean;
}

function visible(v: Visual, now: number | null): boolean {
  if (now === null) return true;
  const avail = v.availableAt ?? v.startTime ?? v.time ?? 0;
  return (avail ?? 0) <= now;
}

function drawBox(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const startTime = v.startTime ?? v.time ?? null;
  const endTime = v.endTime ?? null;
  if (startTime === null || v.top === null || v.top === undefined || v.bottom === null || v.bottom === undefined) return;
  const x1 = coords.x(startTime as number);
  if (x1 === null) return;
  let x2: number | null;
  if (endTime === null || endTime === undefined) {
    x2 = v.extendRight ? env.width : coords.x(startTime as number);
  } else {
    x2 = coords.x(endTime as number);
    if (v.extendRight && env.now !== null && (endTime as number) >= env.now - 60) x2 = env.width;
  }
  if (x2 === null) return;
  const yTop = coords.y(v.top as number);
  const yBottom = coords.y(v.bottom as number);
  if (yTop === null || yBottom === null) return;
  const left = Math.min(x1, x2);
  const right = Math.max(x1, x2);
  const top = Math.min(yTop, yBottom);
  const bottom = Math.max(yTop, yBottom);

  const style = v.style || {};
  const alpha = v.status === 'invalidated' ? 0.35 : v.status === 'mitigated' ? 0.7 : 1;
  ctx.save();
  ctx.globalAlpha = alpha;
  if (style.fillColor) {
    ctx.fillStyle = String(style.fillColor);
    ctx.fillRect(left, top, Math.max(1, right - left), Math.max(1, bottom - top));
  }
  if (style.borderColor) {
    ctx.strokeStyle = String(style.borderColor);
    ctx.lineWidth = Number(style.borderWidth ?? 1);
    ctx.setLineDash(dashFor(style.borderDash as number | undefined));
    // borderSides: 'all' (default) or any combination of t/b/l/r, e.g. 'tb'
    // draws only the two horizontal edges (compact FVG-style zones).
    const sides = String(style.borderSides ?? 'all');
    if (sides === 'all') {
      ctx.strokeRect(left + 0.5, top + 0.5, Math.max(1, right - left) - 1, Math.max(1, bottom - top) - 1);
    } else {
      ctx.beginPath();
      if (sides.includes('t')) {
        ctx.moveTo(left, top + 0.5);
        ctx.lineTo(right, top + 0.5);
      }
      if (sides.includes('b')) {
        ctx.moveTo(left, bottom - 0.5);
        ctx.lineTo(right, bottom - 0.5);
      }
      if (sides.includes('l')) {
        ctx.moveTo(left + 0.5, top);
        ctx.lineTo(left + 0.5, bottom);
      }
      if (sides.includes('r')) {
        ctx.moveTo(right - 0.5, top);
        ctx.lineTo(right - 0.5, bottom);
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }
  const text = (v.label ?? v.session ?? null) as string | null;
  if (text && right - left > 24 && !env.dense) {
    ctx.fillStyle = style.borderColor ? String(style.borderColor) : '#475569';
    ctx.font = '10px ui-monospace, monospace';
    ctx.textBaseline = 'top';
    ctx.fillText(String(text), left + 4, top + 3);
  }
  if (v.status === 'provisional') {
    ctx.strokeStyle = 'rgba(15,23,42,0.25)';
    ctx.setLineDash([2, 4]);
    ctx.strokeRect(left + 0.5, top + 0.5, Math.max(1, right - left) - 1, Math.max(1, bottom - top) - 1);
  }
  ctx.restore();
}

function drawHLine(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const price = v.price as number | undefined;
  const start = v.startTime ?? v.time ?? null;
  if (price === undefined || start === null) return;
  const y = coords.y(price);
  const x1 = coords.x(start as number);
  if (y === null || x1 === null) return;
  let x2: number | null;
  if (v.endTime === null || v.endTime === undefined) {
    x2 = v.extendRight ? env.width : coords.x(start as number);
  } else {
    x2 = coords.x(v.endTime as number);
  }
  if (x2 === null) return;
  const style = v.style || {};
  ctx.save();
  ctx.strokeStyle = String(style.color ?? '#8b7cf6');
  ctx.globalAlpha = Number(style.opacity ?? 0.9);
  ctx.lineWidth = Number(style.lineWidth ?? 1);
  ctx.setLineDash(dashFor(style.lineStyle as number | undefined));
  ctx.beginPath();
  ctx.moveTo(Math.min(x1, x2), y + 0.5);
  ctx.lineTo(Math.max(x1, x2), y + 0.5);
  ctx.stroke();
  if (v.label && (!env.dense || v.alwaysLabel)) {
    ctx.setLineDash([]);
    ctx.fillStyle = String(style.color ?? '#8b7cf6');
    ctx.font = '10px ui-monospace, monospace';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    ctx.fillText(String(v.label), Math.max(x1, x2) - 3, y - 2);
    ctx.textAlign = 'left';
  }
  ctx.restore();
}

function drawVLine(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const t = (v.time ?? v.startTime) as number | undefined;
  if (t === undefined) return;
  const x = coords.x(t);
  if (x === null) return;
  const style = v.style || {};
  ctx.save();
  ctx.strokeStyle = String(style.color ?? 'rgba(15,23,42,0.25)');
  ctx.setLineDash(dashFor(style.lineStyle as number | undefined));
  ctx.lineWidth = Number(style.lineWidth ?? 1);
  ctx.beginPath();
  ctx.moveTo(x + 0.5, 0);
  ctx.lineTo(x + 0.5, env.height);
  ctx.stroke();
  ctx.restore();
}

function drawTrendLine(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const t0 = (v.startTime ?? v.time) as number | undefined;
  const t1 = (v.endTime ?? v.startTime ?? v.time) as number | undefined;
  const p0 = (v.startPrice ?? v.price) as number | undefined;
  const p1 = (v.endPrice ?? v.price) as number | undefined;
  if (t0 === undefined || t1 === undefined || p0 === undefined || p1 === undefined) return;
  const x0 = coords.x(t0);
  const x1 = coords.x(t1);
  const y0 = coords.y(p0);
  const y1 = coords.y(p1);
  if (x0 === null || x1 === null || y0 === null || y1 === null) return;
  const style = v.style || {};
  const col = String(style.color ?? '#8b7cf6');
  ctx.save();
  ctx.strokeStyle = col;
  ctx.lineWidth = Number(style.lineWidth ?? 1);
  ctx.setLineDash(dashFor(style.lineStyle as number | undefined));
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  ctx.lineTo(x1, y1);
  ctx.stroke();
  const text = (v.label ?? v.text) as string | null;
  if (text && !env.dense) {
    ctx.setLineDash([]);
    ctx.font = 'bold 10px ui-monospace, monospace';
    const w = ctx.measureText(String(text)).width;
    const midX = (x0 + x1) / 2;
    ctx.fillStyle = 'rgba(255,255,255,0.92)';
    ctx.fillRect(midX - w / 2 - 3, y1 - 15, w + 6, 13);
    ctx.fillStyle = col;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(text), midX, y1 - 8);
  }
  ctx.restore();
}

function drawPolyline(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const pts = v.points as [number, number][] | undefined;
  if (!pts || pts.length < 2) return;
  const style = v.style || {};
  ctx.save();
  ctx.strokeStyle = String(style.color ?? '#8b7cf6');
  ctx.lineWidth = Number(style.lineWidth ?? 1);
  ctx.beginPath();
  let started = false;
  for (const [t, p] of pts) {
    const x = coords.x(t);
    const y = coords.y(p);
    if (x === null || y === null) continue;
    if (!started) {
      ctx.moveTo(x, y);
      started = true;
    } else {
      ctx.lineTo(x, y);
    }
  }
  ctx.stroke();
  ctx.restore();
}

// Visuals saved before the light theme still carry the old dark chip colours:
// map them onto their light equivalents so old backtests stay readable.
const LIGHT_FIX: Record<string, string> = {
  'rgba(10,13,18,0.85)': 'rgba(255,255,255,0.90)',
  'rgba(10,13,18,0.8)': 'rgba(255,255,255,0.88)',
  '#7c8798': '#475569',
  '#c8cdd6': '#334155',
  '#e6ebf2': '#0f172a',
};

function lightColor(value: unknown): string | undefined {
  if (value === undefined || value === null) return undefined;
  const s = String(value);
  return LIGHT_FIX[s] ?? s;
}

function drawLabel(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const t = (v.startTime ?? v.time) as number | undefined;
  const p = (v.price as number | undefined) ?? null;
  const text = v.text as string | undefined;
  if (t === undefined || text === undefined) return;
  const x = coords.x(t);
  if (x === null) return;
  const y = p !== null ? coords.y(p) : null;
  if (y === null) return;
  const style = v.style || {};
  ctx.save();
  const size = Number(style.fontSize ?? 10);
  const weight = style.bold === false ? '' : 'bold ';
  ctx.font = `${weight}${size}px ui-monospace, monospace`;
  const w = ctx.measureText(String(text)).width;
  const above = v.position !== 'below';
  const h = size + 5;
  const boxY = above ? y - h - 4 : y + 4;
  ctx.fillStyle = lightColor(style.backgroundColor) ?? 'rgba(255,255,255,0.88)';
  ctx.fillRect(x - w / 2 - 3, boxY, w + 6, h);
  if (style.borderColor) {
    ctx.strokeStyle = lightColor(style.borderColor) ?? String(style.borderColor);
    ctx.lineWidth = 1;
    ctx.strokeRect(x - w / 2 - 2.5, boxY + 0.5, w + 5, h - 1);
  }
  ctx.fillStyle = lightColor(style.color) ?? '#334155';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(String(text), x, boxY + h / 2 + 0.5);
  ctx.restore();
}

function drawMarker(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const t = (v.startTime ?? v.time) as number | undefined;
  const p = v.price as number | undefined;
  if (t === undefined || p === undefined) return;
  const x = coords.x(t);
  const y = coords.y(p);
  if (x === null || y === null) return;
  const style = v.style || {};
  const col = lightColor(style.color) ?? '#b45309';
  const above = (v.position ?? 'aboveBar') === 'aboveBar';
  const dir = above ? -1 : 1;
  const size = 6;
  ctx.save();
  ctx.fillStyle = col;
  ctx.strokeStyle = col;
  const shape = v.shape ?? 'circle';
  if (shape === 'arrowDown' || shape === 'arrowUp') {
    const tipY = y + dir * 4;
    ctx.beginPath();
    ctx.moveTo(x, tipY);
    ctx.lineTo(x - size, tipY - dir * size);
    ctx.lineTo(x + size, tipY - dir * size);
    ctx.closePath();
    ctx.fill();
  } else {
    ctx.beginPath();
    ctx.arc(x, y + dir * 10, 3, 0, Math.PI * 2);
    ctx.fill();
  }
  if (v.text && !env.dense) {
    ctx.font = 'bold 10px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(v.text), x, y + dir * 20);
  }
  ctx.restore();
}

function drawCircle(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const t = (v.time ?? v.startTime) as number | undefined;
  const p = v.price as number | undefined;
  if (t === undefined || p === undefined) return;
  const x = coords.x(t);
  const y = coords.y(p);
  if (x === null || y === null) return;
  const style = v.style || {};
  ctx.save();
  ctx.strokeStyle = String(style.borderColor ?? style.color ?? '#f0b90b');
  ctx.fillStyle = String(style.fillColor ?? 'rgba(240,185,11,0.12)');
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.arc(x, y, Number(style.radius ?? 6), 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.restore();
}

function drawRiskReward(env: DrawEnv, v: Visual): void {
  const { ctx, coords } = env;
  const t0 = (v.startTime ?? v.time) as number | undefined;
  const t1 = (v.endTime ?? v.startTime ?? v.time) as number | undefined;
  const entry = v.point ? v.point[1] : (v.entryPrice as number | undefined);
  const sl = v.bottom as number | undefined;
  const tp = v.top as number | undefined;
  if (t0 === undefined || t1 === undefined || entry === undefined) return;
  const x0 = coords.x(t0);
  const x1 = coords.x(t1);
  const yE = coords.y(entry);
  if (x0 === null || x1 === null || yE === null) return;
  const left = Math.min(x0, x1);
  const right = Math.max(x0, x1);
  ctx.save();
  if (tp !== undefined) {
    const yT = coords.y(tp);
    if (yT !== null) {
      ctx.fillStyle = 'rgba(8,153,129,0.13)';
      ctx.fillRect(left, Math.min(yE, yT), right - left, Math.abs(yE - yT));
      ctx.strokeStyle = 'rgba(8,153,129,0.6)';
      ctx.setLineDash(drawDash());
      ctx.strokeRect(left, Math.min(yE, yT), right - left, Math.abs(yE - yT));
    }
  }
  if (sl !== undefined) {
    const yS = coords.y(sl);
    if (yS !== null) {
      ctx.fillStyle = 'rgba(242,54,69,0.13)';
      ctx.fillRect(left, Math.min(yE, yS), right - left, Math.abs(yE - yS));
      ctx.strokeStyle = 'rgba(242,54,69,0.6)';
      ctx.setLineDash(drawDash());
      ctx.strokeRect(left, Math.min(yE, yS), right - left, Math.abs(yE - yS));
    }
  }
  ctx.setLineDash([]);
  ctx.strokeStyle = 'rgba(15,23,42,0.45)';
  ctx.beginPath();
  ctx.moveTo(left, yE + 0.5);
  ctx.lineTo(right, yE + 0.5);
  ctx.stroke();
  ctx.restore();
}

function drawDash(): number[] {
  return [3, 3];
}

function drawVisual(env: DrawEnv, v: Visual): void {
  switch (v.type) {
    case 'rectangle':
    case 'sessionBox':
      drawBox(env, v);
      break;
    case 'horizontalLine':
      drawHLine(env, v);
      break;
    case 'verticalLine':
      drawVLine(env, v);
      break;
    case 'trendLine':
      drawTrendLine(env, v);
      break;
    case 'polyline':
    case 'indicatorSeries':
      drawPolyline(env, v);
      break;
    case 'label':
      drawLabel(env, v);
      break;
    case 'marker':
      drawMarker(env, v);
      break;
    case 'circle':
      drawCircle(env, v);
      break;
    case 'arrow':
      drawTrendLine(env, { ...v, style: { ...(v.style || {}), color: v.style?.color ?? '#f0b90b' } });
      break;
    case 'riskRewardBox':
      drawRiskReward(env, v);
      break;
    default:
      break;
  }
}

// ── the primitive ─────────────────────────────────────────────────────────
export interface OverlayOptions {
  now?: number | null;         // replay clock: hide anything not yet available
  show?: Record<string, boolean>;
}

export class OverlayPrimitive implements ISeriesPrimitive<Time> {
  private _requestUpdate?: () => void;
  private visuals: Visual[] = [];
  private coords: Coordinates | null = null;
  private options: OverlayOptions = {};

  attached(param: { requestUpdate: () => void }): void {
    this._requestUpdate = param.requestUpdate;
  }

  detached(): void {
    this._requestUpdate = undefined;
  }

  setData(visuals: Visual[], coords: Coordinates, options: OverlayOptions = {}): void {
    this.visuals = visuals;
    this.coords = coords;
    this.options = options;
    this._requestUpdate?.();
  }

  updateAllViews(): void {
    /* coordinates are computed at draw time */
  }

  paneViews(): readonly IPrimitivePaneView[] {
    const view: AnyView = {
      zOrder: () => 'normal',
      renderer: (): IPrimitivePaneRenderer => ({
        draw: (target) => {
          const coords = this.coords;
          if (!coords) return;
          target.useMediaCoordinateSpace((scope) => {
            const ctx = scope.context as CanvasRenderingContext2D;
            const barSpacing = coords.chart.timeScale().options().barSpacing ?? 6;
            const env: DrawEnv = {
              ctx,
              width: scope.mediaSize.width,
              height: scope.mediaSize.height,
              coords,
              now: this.options.now ?? null,
              dense: barSpacing < 4,
            };
            const show = this.options.show || {};
            const drawn = this.visuals.filter(
              (v) => v.type !== 'candleColor' && show[v.indicatorId] !== false && visible(v, env.now),
            );
            // boxes, zones and lines first, then the text labels on top: a label
            // must never be hidden behind an order block or a session box.
            for (const pass of [false, true]) {
              for (const v of drawn) {
                if ((v.type === 'label') !== pass) continue;
                ctx.save();
                try {
                  drawVisual(env, v);
                } catch {
                  /* a malformed element must never break the chart */
                }
                ctx.restore();
              }
            }
          });
        },
      }),
    };
    return [view as unknown as IPrimitivePaneView];
  }
}

// ── candle colouring primitive ────────────────────────────────────────────
export class CandleColorPrimitive implements ISeriesPrimitive<Time> {
  private _requestUpdate?: () => void;
  private colors = new Map<number, CandleColor>();
  private candles = new Map<number, Candle>();
  private coords: Coordinates | null = null;
  private enabled = true;

  attached(param: { requestUpdate: () => void }): void {
    this._requestUpdate = param.requestUpdate;
  }

  detached(): void {
    this._requestUpdate = undefined;
  }

  setData(colors: CandleColor[], candles: Candle[], coords: Coordinates): void {
    this.colors = new Map(colors.map((c) => [c.time, c]));
    this.candles = new Map(candles.map((c) => [c.time, c]));
    this.coords = coords;
    this._requestUpdate?.();
  }

  setEnabled(value: boolean): void {
    this.enabled = value;
    this._requestUpdate?.();
  }

  paneViews(): readonly IPrimitivePaneView[] {
    const view: AnyView = {
      zOrder: () => 'top',
      renderer: (): IPrimitivePaneRenderer => ({
        draw: (target) => {
          if (!this.enabled || !this.coords) return;
          const coords = this.coords;
          target.useMediaCoordinateSpace((scope) => {
            const ctx = scope.context as CanvasRenderingContext2D;
            const spacing = coords.chart.timeScale().options().barSpacing ?? 6;
            const halfWidth = Math.max(1, Math.min(6, spacing * 0.35));
            this.colors.forEach((color, time) => {
              const candle = this.candles.get(time);
              if (!candle) return;
              const x = coords.x(time);
              if (x === null) return;
              const yHigh = coords.y(candle.high);
              const yLow = coords.y(candle.low);
              const yOpen = coords.y(candle.open);
              const yClose = coords.y(candle.close);
              if (yHigh === null || yLow === null || yOpen === null || yClose === null) return;
              ctx.fillStyle = color.color;
              ctx.strokeStyle = color.wickColor || color.color;
              ctx.lineWidth = 1;
              ctx.beginPath();
              ctx.moveTo(x + 0.5, yHigh);
              ctx.lineTo(x + 0.5, yLow);
              ctx.stroke();
              const bodyTop = Math.min(yOpen, yClose);
              const bodyHeight = Math.max(1, Math.abs(yOpen - yClose));
              ctx.fillRect(x - halfWidth, bodyTop, halfWidth * 2, bodyHeight);
            });
          });
        },
      }),
    };
    return [view as unknown as IPrimitivePaneView];
  }
}

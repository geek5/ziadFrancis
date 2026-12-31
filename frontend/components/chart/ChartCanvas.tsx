'use client';

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  TickMarkType,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type Logical,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { CandleColorPrimitive, Coordinates, OverlayPrimitive } from '@/renderers/overlay';
import { nyParts } from '@/lib/time';
import { loadJson, saveJson } from '@/lib/store';
import type { Drawing } from '@/lib/drawings';
import type { Candle, CandleColor, Visual } from '@/types';

/** Lightweight Charts formats in the browser timezone; every session rule here is
 * expressed in New York time, so the axis and the crosshair are formatted in NY. */
function nyTick(time: Time, kind: TickMarkType): string {
  if (typeof time !== 'number') return String(time);
  const p = nyParts(time);
  if (kind === TickMarkType.Year) return p.year;
  if (kind === TickMarkType.Month) return `${p.year}-${p.month}`;
  if (kind === TickMarkType.DayOfMonth) return `${p.day}/${p.month}`;
  return `${p.hour}:${p.minute}`;
}

function nyCrosshair(time: Time): string {
  if (typeof time !== 'number') return String(time);
  const p = nyParts(time);
  return `${p.day}/${p.month} ${p.hour}:${p.minute}:${p.second} NY`;
}

export interface ChartCanvasProps {
  candles: Candle[];
  visuals?: Visual[];
  candleColors?: CandleColor[];
  barSeconds?: number;
  height?: number;
  /** replay clock: elements with availableAt > now are hidden */
  now?: number | null;
  show?: Record<string, boolean>;
  showOverlay?: boolean;
  showCandleColors?: boolean;
  /** display options (volume pane is off unless asked for) */
  showVolume?: boolean;
  showGrid?: boolean;
  showLastPrice?: boolean;
  showWicks?: boolean;
  onReady?: (api: ChartApi) => void;
  onCrosshair?: (time: number | null) => void;
  onVisibleRange?: (range: { from: number; to: number }) => void;
  /** click on the chart pane, with the price under the cursor */
  onPointClick?: (p: { time: number; price: number }) => void;
  /** cursor style hint (drawing tools arm a crosshair) */
  cursor?: string;
  /** timeframe buttons shown next to "Agrandir" (bar by bar, side by side) */
  timeframes?: string[];
  timeframe?: string;
  onTimeframeChange?: (tf: string) => void;
  /** mark the execution timeframe of the backtest */
  execTimeframe?: string;
  /**
   * Create a timeframe that is not in the list: the callback returns the
   * canonical name or the reason it cannot be built (Python only aggregates
   * multiples of the stored data).
   */
  onAddTimeframe?: (raw: string) => { tf?: string; error?: string };
  /** timeframes created by the user (they get a remove button) */
  customTimeframes?: string[];
  onRemoveTimeframe?: (tf: string) => void;
  /** finest data available, in seconds, shown as a hint in the add panel */
  baseSeconds?: number;
  /** extra controls shown in the same collapsible bar (drawing tools, options) */
  hud?: ReactNode;
  /**
   * Drawings rendered on the chart: a click selects one (or clears the
   * selection) and the selected one shows draggable handles.
   */
  drawings?: Drawing[];
  selectedDrawingId?: string | null;
  onSelectDrawing?: (id: string | null) => void;
  /** called while a handle is dragged, with the new anchor values */
  onChangeDrawing?: (id: string, patch: Partial<Drawing>) => void;
}

/** handles of a drawing: its anchors, plus one in the middle to move it all */
function handlesOf(d: Drawing): { key: string; t: number; p: number }[] {
  if (d.kind === 'hline' || d.kind === 'vline') {
    return [{ key: 'body', t: d.t1, p: d.p1 }];
  }
  const t2 = d.t2 ?? d.t1;
  const p2 = d.p2 ?? d.p1;
  return [
    { key: 'a1', t: d.t1, p: d.p1 },
    { key: 'a2', t: t2, p: p2 },
    { key: 'body', t: (d.t1 + t2) / 2, p: (d.p1 + p2) / 2 },
  ];
}

/** shortest distance from a point to a segment, in pixels */
function distToSegment(
  px: number,
  py: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len2 = dx * dx + dy * dy;
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2));
  const cx = x1 + t * dx;
  const cy = y1 + t * dy;
  return Math.hypot(px - cx, py - cy);
}

export interface ChartApi {
  chart: IChartApi;
  series: ISeriesApi<'Candlestick'>;
  setVisibleRange: (from: number, to: number) => void;
  scrollToTime: (time: number) => void;
  fitContent: () => void;
  screenshot: () => void;
}

const BG = '#ffffff';
const GRID = '#eef2f7';
const TEXT = '#64748b';
const AXIS = '#e2e8f0';
const CROSSHAIR = '#94a3b8';
const UP = '#089981';
const DOWN = '#f23645';

export default function ChartCanvas({
  candles,
  visuals = [],
  candleColors = [],
  barSeconds = 15,
  height = 520,
  now = null,
  show,
  showOverlay = true,
  showCandleColors = true,
  showVolume = false,
  showGrid = true,
  showLastPrice = true,
  showWicks = true,
  onReady,
  onCrosshair,
  onVisibleRange,
  onPointClick,
  cursor,
  timeframes,
  timeframe,
  onTimeframeChange,
  execTimeframe,
  onAddTimeframe,
  customTimeframes = [],
  onRemoveTimeframe,
  baseSeconds = 15,
  hud,
  drawings,
  selectedDrawingId = null,
  onSelectDrawing,
  onChangeDrawing,
}: ChartCanvasProps) {
  const clickRef = useRef(onPointClick);
  clickRef.current = onPointClick;
  const drawingsRef = useRef<Drawing[]>([]);
  drawingsRef.current = drawings ?? [];
  const selRef = useRef<string | null>(null);
  selRef.current = selectedDrawingId;
  const selectRef = useRef(onSelectDrawing);
  selectRef.current = onSelectDrawing;
  const changeRef = useRef(onChangeDrawing);
  changeRef.current = onChangeDrawing;
  const layerRef = useRef<HTMLDivElement | null>(null);
  const barSecondsRef = useRef(barSeconds);
  barSecondsRef.current = barSeconds;
  // "Agrandir" is a display-only toggle: the chart fills the window, nothing
  // else changes (same data, same drawings, same primitives).
  const [maximized, setMaximized] = useState(false);
  // the whole control bar (Agrandir, timeframes, tools) can be folded away so
  // nothing sits on the candles; the choice is remembered.
  const HUD_KEY = 'sm.chart.hud.v1';
  const [hudOpen, setHudOpen] = useState(true);
  useEffect(() => {
    setHudOpen(loadJson<{ open?: boolean }>(HUD_KEY, {}).open !== false);
  }, []);
  const toggleHud = () => {
    setHudOpen((v) => {
      saveJson(HUD_KEY, { open: !v });
      return !v;
    });
  };
  const [addTfOpen, setAddTfOpen] = useState(false);
  const [addTfValue, setAddTfValue] = useState('');
  const [addTfError, setAddTfError] = useState<string | null>(null);
  useEffect(() => {
    if (!maximized) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMaximized(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [maximized]);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const overlayRef = useRef<OverlayPrimitive | null>(null);
  const colorRef = useRef<CandleColorPrimitive | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);

  const selectedDrawing = useMemo(
    () => (drawings ?? []).find((d) => d.id === selectedDrawingId) ?? null,
    [drawings, selectedDrawingId],
  );
  const times = useMemo(() => candles.map((c) => c.time), [candles]);
  const timesRef = useRef<number[]>(times);
  timesRef.current = times;

  // ── drawing interaction helpers (pixels <-> time/price) ─────────────────
  function dataToPixel(t: number, p: number): { x: number; y: number } | null {
    const chart = chartRef.current;
    const series = seriesRef.current;
    if (!chart || !series) return null;
    const ts = timesRef.current;
    let x = chart.timeScale().timeToCoordinate(t as UTCTimestamp);
    if (x === null && ts.length) {
      // anchor outside the loaded data: extrapolate from the nearest bar
      const step = Math.max(1, barSecondsRef.current);
      const base = t >= ts[ts.length - 1] ? ts.length - 1 : 0;
      const logical = base + (t - ts[base]) / step;
      x = chart.timeScale().logicalToCoordinate(logical as Logical);
    }
    const y = series.priceToCoordinate(p);
    if (x === null || y === null) return null;
    return { x, y };
  }

  function pixelToData(clientX: number, clientY: number): { time: number; price: number } | null {
    const el = containerRef.current;
    const chart = chartRef.current;
    const series = seriesRef.current;
    if (!el || !chart || !series) return null;
    const r = el.getBoundingClientRect();
    const logical = chart.timeScale().coordinateToLogical(clientX - r.left);
    const ts = timesRef.current;
    if (logical === null || !ts.length) return null;
    const i = Math.round(logical);
    const step = Math.max(1, barSecondsRef.current);
    const time =
      i < 0
        ? ts[0] + i * step
        : i >= ts.length
          ? ts[ts.length - 1] + (i - ts.length + 1) * step
          : ts[i];
    const price = series.coordinateToPrice(clientY - r.top);
    if (price === null) return null;
    return { time, price };
  }

  /** put every handle of the selected drawing at its pixel position */
  function layoutHandles(): void {
    const layer = layerRef.current;
    if (!layer) return;
    const d = drawingsRef.current.find((x) => x.id === selRef.current);
    if (!d) return;
    const handles = handlesOf(d);
    for (const el of Array.from(layer.querySelectorAll<HTMLElement>('[data-handle]'))) {
      const h = handles.find((x) => x.key === el.dataset.handle);
      const px = h ? dataToPixel(h.t, h.p) : null;
      if (!px) {
        el.style.display = 'none';
        continue;
      }
      el.style.display = '';
      el.style.transform = `translate(${px.x}px, ${px.y}px) translate(-50%, -50%)`;
    }
  }

  /** drawing under the cursor, if any (click to select) */
  function hitTest(clientX: number, clientY: number): string | null {
    const el = containerRef.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const px = clientX - r.left;
    const py = clientY - r.top;
    let best: { id: string; d: number } | null = null;
    for (const d of drawingsRef.current) {
      let dist = Infinity;
      if (d.kind === 'hline') {
        const a = dataToPixel(d.t1, d.p1);
        if (a) dist = Math.abs(py - a.y);
      } else if (d.kind === 'vline') {
        const a = dataToPixel(d.t1, d.p1);
        if (a) dist = Math.abs(px - a.x);
      } else {
        const a = dataToPixel(d.t1, d.p1);
        const b = dataToPixel(d.t2 ?? d.t1, d.p2 ?? d.p1);
        if (a && b) {
          dist = distToSegment(px, py, a.x, a.y, b.x, b.y);
          if (d.kind === 'rect' || d.kind === 'ruler') {
            const inside = px >= Math.min(a.x, b.x) && px <= Math.max(a.x, b.x)
              && py >= Math.min(a.y, b.y) && py <= Math.max(a.y, b.y);
            if (inside) dist = Math.min(dist, 6);
          }
        }
      }
      if (dist <= 8 && (!best || dist < best.d)) best = { id: d.id, d: dist };
    }
    return best?.id ?? null;
  }

  /** drag a handle: anchors move one point, 'body' moves the whole drawing */
  function startDrag(e: React.PointerEvent, key: string): void {
    e.preventDefault();
    e.stopPropagation();
    const id = selRef.current;
    const src = drawingsRef.current.find((x) => x.id === id);
    if (!id || !src) return;
    const start = pixelToData(e.clientX, e.clientY);
    if (!start) return;
    const orig: Drawing = { ...src };
    let moved = false;
    const move = (ev: PointerEvent) => {
      const p = pixelToData(ev.clientX, ev.clientY);
      if (!p) return;
      moved = true;
      if (key === 'body') {
        const dt = p.time - start.time;
        const dp = p.price - start.price;
        changeRef.current?.(id, {
          t1: orig.t1 + dt,
          p1: orig.p1 + dp,
          ...(orig.t2 !== undefined
            ? { t2: (orig.t2 ?? orig.t1) + dt, p2: (orig.p2 ?? orig.p1) + dp }
            : {}),
        });
      } else if (key === 'a1') {
        changeRef.current?.(id, { t1: p.time, p1: p.price });
      } else {
        changeRef.current?.(id, { t2: p.time, p2: p.price });
      }
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      if (moved) layoutHandles();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  }

  // keep the handles glued to their anchors after every render
  useEffect(() => {
    layoutHandles();
  });

  // ── create the chart once ──────────────────────────────────────────────
  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: BG },
        textColor: TEXT,
        fontSize: 11,
        fontFamily: 'ui-monospace, monospace',
      },
      grid: { vertLines: { color: GRID }, horzLines: { color: GRID } },
      // The volume histogram lives in its own pane, so the price pane keeps a
      // single job: filling the height with the visible candles (scaled on price).
      rightPriceScale: { borderColor: AXIS, autoScale: true, scaleMargins: { top: 0.06, bottom: 0.06 } },
      timeScale: {
        borderColor: AXIS,
        timeVisible: true,
        secondsVisible: true,
        rightOffset: 4,
        tickMarkFormatter: (time: Time, kind: TickMarkType) => nyTick(time, kind),
      },
      localization: { timeFormatter: (time: Time) => nyCrosshair(time) },
      crosshair: {
        mode: 0,
        vertLine: { color: CROSSHAIR, labelBackgroundColor: AXIS },
        horzLine: { color: CROSSHAIR, labelBackgroundColor: AXIS },
      },
      autoSize: true,
    });
    const series = chart.addSeries(CandlestickSeries, {
      // thin clean candles, readable on the white chart
      upColor: UP,
      downColor: DOWN,
      borderVisible: true,
      borderUpColor: UP,
      borderDownColor: DOWN,
      wickVisible: true,
      wickUpColor: UP,
      wickDownColor: DOWN,
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
    });
    // The volume histogram is optional (see the volume effect below): it is
    // created in its own pane only when the display options ask for it.

    const overlay = new OverlayPrimitive();
    series.attachPrimitive(overlay);
    const candleColor = new CandleColorPrimitive();
    series.attachPrimitive(candleColor);

    chartRef.current = chart;
    seriesRef.current = series;
    overlayRef.current = overlay;
    colorRef.current = candleColor;

    if (onCrosshair) {
      chart.subscribeCrosshairMove((param) => {
        onCrosshair(param.time ? Number(param.time) : null);
      });
    }
    chart.subscribeClick((param) => {
      const cb = clickRef.current;
      if (!param.point || !param.time) return;
      // a click on a drawing selects it (only when no drawing tool is armed,
      // which the pages signal by not passing onSelectDrawing)
      const sel = selectRef.current;
      if (sel) {
        const rect = containerRef.current?.getBoundingClientRect();
        const hit = rect
          ? hitTest(rect.left + param.point.x, rect.top + param.point.y)
          : null;
        if (hit) {
          sel(hit);
          return;
        }
        if (selRef.current && selRef.current !== hit) sel(null);
      }
      if (!cb) return;
      const price = series.coordinateToPrice(param.point.y);
      if (price === null) return;
      cb({ time: Number(param.time), price });
    });
    // handles must follow the candles when the chart is scrolled or zoomed
    chart.timeScale().subscribeVisibleLogicalRangeChange(() => layoutHandles());
    const ro = new ResizeObserver(() => layoutHandles());
    if (containerRef.current) ro.observe(containerRef.current);
    if (onVisibleRange) {
      chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range) return;
        const t = timesRef.current;
        const from = t[Math.max(0, Math.floor(range.from))] ?? 0;
        const to = t[Math.min(t.length - 1, Math.ceil(range.to))] ?? 0;
        onVisibleRange({ from, to });
      });
    }
    if (onReady) {
      onReady({
        chart,
        series,
        setVisibleRange: (from: number, to: number) => {
          chart.timeScale().setVisibleRange({ from: from as UTCTimestamp, to: to as UTCTimestamp });
        },
        scrollToTime: (time: number) => {
          const t = timesRef.current;
          const idx = t.findIndex((x) => x >= time);
          if (idx < 0) return;
          chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, idx - 80), to: idx + 80 });
        },
        fitContent: () => chart.timeScale().fitContent(),
        screenshot: () => {
          /* placeholder — canvas export handled by the browser */
        },
      });
    }

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      overlayRef.current = null;
      colorRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── feed candles ───────────────────────────────────────────────────────
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    series.setData(
      candles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );
  }, [candles]);

  // ── volume pane (created/removed on demand) ────────────────────────────
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    let volume = volumeRef.current;
    if (showVolume && !volume) {
      volume = chart.addSeries(
        HistogramSeries,
        { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false },
        1,
      );
      volume.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.0 } });
      volumeRef.current = volume;
      chart.panes()[1]?.setHeight(88);
    } else if (!showVolume && volume) {
      chart.removeSeries(volume);
      volumeRef.current = null;
      volume = null;
    }
    if (volume) {
      volume.setData(
        candles.map((c) => ({
          time: c.time as UTCTimestamp,
          value: c.volume,
          color: c.close >= c.open ? 'rgba(8,153,129,0.35)' : 'rgba(242,54,69,0.35)',
        })),
      );
    }
  }, [showVolume, candles]);

  // ── display options ────────────────────────────────────────────────────
  useEffect(() => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    if (!chart || !series) return;
    chart.applyOptions({
      grid: showGrid
        ? { vertLines: { visible: true, color: GRID }, horzLines: { visible: true, color: GRID } }
        : { vertLines: { visible: false }, horzLines: { visible: false } },
    });
    series.applyOptions({
      wickVisible: showWicks,
      lastValueVisible: showLastPrice,
      priceLineVisible: showLastPrice,
    });
  }, [showGrid, showWicks, showLastPrice]);

  // ── feed visuals / colours ─────────────────────────────────────────────
  useEffect(() => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    const overlay = overlayRef.current;
    const colorPrim = colorRef.current;
    if (!chart || !series || !overlay || !colorPrim) return;
    const coords = new Coordinates(chart, series, times, barSeconds);
    overlay.setData(showOverlay ? visuals : [], coords, { now, show });
    colorPrim.setData(candleColors, candles, coords);
    colorPrim.setEnabled(showCandleColors);
  }, [visuals, candleColors, candles, times, barSeconds, now, show, showOverlay, showCandleColors]);

  return (
    <div
      className={
        maximized
          ? 'fixed inset-0 z-[60] bg-base p-2'
          : 'relative w-full'
      }
    >
      <div className="absolute left-1 top-1 z-20 flex items-start gap-1">
        <button
          type="button"
          onClick={toggleHud}
          title={hudOpen ? 'Masquer la barre du graphique' : 'Afficher la barre du graphique'}
          className="btn px-1.5 py-0.5 font-mono text-[10px] opacity-60 transition hover:opacity-100"
        >
          {hudOpen ? '▾' : `▸ ${timeframe ?? ''}`}
        </button>
        {hudOpen && (
          <div className="flex max-w-[calc(100vw-3rem)] flex-wrap items-center gap-1 rounded border border-line bg-panel/90 p-1">
            <button
              type="button"
              onClick={() => setMaximized((v) => !v)}
              title={maximized ? 'Réduire le graphique (Échap)' : 'Agrandir le graphique'}
              className="btn px-2 py-0.5 text-[10px]"
            >
              {maximized ? '⤡ Réduire' : '⤢ Agrandir'}
            </button>
            {timeframes && timeframes.length > 0 && (
              <div className="flex items-center gap-px rounded border border-line bg-panel/90 p-px">
                {timeframes.map((tf) => {
                  const active = tf === timeframe;
                  const custom = customTimeframes.includes(tf);
                  return (
                    <button
                      key={tf}
                      type="button"
                      onClick={() => onTimeframeChange?.(tf)}
                      title={
                        tf === execTimeframe
                          ? `${tf} — timeframe d'exécution du backtest`
                          : `Graphique en ${tf}`
                      }
                      className={`px-1.5 py-0.5 font-mono text-[10px] transition ${
                        active
                          ? 'rounded-sm bg-panel2 text-ink'
                          : 'text-muted hover:text-ink'
                      }`}
                    >
                      {tf}
                      {tf === execTimeframe && (
                        <span className="text-[8px] opacity-60"> exec</span>
                      )}
                      {custom && <span className="text-[8px] opacity-50"> *</span>}
                    </button>
                  );
                })}
                {onAddTimeframe && (
                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => {
                        setAddTfOpen((v) => !v);
                        setAddTfError(null);
                      }}
                      title="Créer une timeframe"
                      className="px-1.5 py-0.5 font-mono text-[10px] text-muted transition hover:text-ink"
                    >
                      +
                    </button>
                    {addTfOpen && (
                      <div className="absolute left-0 top-full z-30 mt-1 w-56 rounded border border-line bg-panel p-2 shadow-lg">
                        <div className="flex gap-1">
                          <input
                            className="input h-6 w-full px-1 py-0 text-[11px]"
                            placeholder="ex. 45s, 2m, 3h"
                            value={addTfValue}
                            onChange={(e) => {
                              setAddTfValue(e.target.value);
                              setAddTfError(null);
                            }}
                            onKeyDown={(e) => {
                              if (e.key !== 'Enter') return;
                              const r = onAddTimeframe(addTfValue);
                              if (r.tf) {
                                setAddTfValue('');
                                setAddTfError(null);
                                setAddTfOpen(false);
                              } else setAddTfError(r.error ?? 'invalide');
                            }}
                          />
                          <button
                            className="btn h-6 px-2 py-0 text-[10px]"
                            onClick={() => {
                              const r = onAddTimeframe(addTfValue);
                              if (r.tf) {
                                setAddTfValue('');
                                setAddTfError(null);
                                setAddTfOpen(false);
                              } else setAddTfError(r.error ?? 'invalide');
                            }}
                          >
                            Add
                          </button>
                        </div>
                        <div className="mt-1 text-[10px] text-muted">
                          multiple de {baseSeconds}s · au moins {baseSeconds}s
                        </div>
                        {addTfError && (
                          <div className="mt-1 text-[10px] text-bear">{addTfError}</div>
                        )}
                        {customTimeframes.length > 0 && (
                          <div className="mt-2 border-t border-line pt-1">
                            <div className="text-[10px] text-muted">Mes timeframes</div>
                            <div className="mt-1 flex flex-wrap gap-1">
                              {customTimeframes.map((tf) => (
                                <span
                                  key={tf}
                                  className="chip flex items-center gap-1 font-mono text-[10px]"
                                >
                                  {tf}
                                  <button
                                    className="text-muted hover:text-bear"
                                    title={`Retirer ${tf}`}
                                    onClick={() => onRemoveTimeframe?.(tf)}
                                  >
                                    ✕
                                  </button>
                                </span>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
            {hud}
          </div>
        )}
      </div>
      <div
        className="relative w-full"
        style={{ height: maximized ? 'calc(100vh - 16px)' : height }}
      >
        <div
          ref={containerRef}
          style={{ position: 'absolute', inset: 0, cursor: cursor || undefined }}
          className="h-full w-full"
        />
        {selectedDrawing && (
          <div ref={layerRef} className="pointer-events-none absolute inset-0 z-[5]">
            {handlesOf(selectedDrawing).map((h) => (
              <div
                key={h.key}
                data-handle={h.key}
                title={h.key === 'body' ? 'Déplacer' : 'Déplacer ce point'}
                onPointerDown={(e) => startDrag(e, h.key)}
                className={`pointer-events-auto absolute left-0 top-0 cursor-grab rounded-sm border border-white shadow hover:scale-125 ${
                  h.key === 'body'
                    ? 'h-2.5 w-2.5 bg-[#f0b90b]'
                    : 'h-2.5 w-2.5 bg-[#334155]'
                }`}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

'use client';

import { useEffect, useMemo, useRef } from 'react';
import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  TickMarkType,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { CandleColorPrimitive, Coordinates, OverlayPrimitive } from '@/renderers/overlay';
import { nyParts } from '@/lib/time';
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
  onReady?: (api: ChartApi) => void;
  onCrosshair?: (time: number | null) => void;
  onVisibleRange?: (range: { from: number; to: number }) => void;
  /** click on the chart pane, with the price under the cursor */
  onPointClick?: (p: { time: number; price: number }) => void;
  /** cursor style hint (drawing tools arm a crosshair) */
  cursor?: string;
}

export interface ChartApi {
  chart: IChartApi;
  series: ISeriesApi<'Candlestick'>;
  setVisibleRange: (from: number, to: number) => void;
  scrollToTime: (time: number) => void;
  fitContent: () => void;
  screenshot: () => void;
}

const BG = '#0a0d12';
const GRID = '#161b25';
const TEXT = '#7c8798';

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
  onReady,
  onCrosshair,
  onVisibleRange,
  onPointClick,
  cursor,
}: ChartCanvasProps) {
  const clickRef = useRef(onPointClick);
  clickRef.current = onPointClick;
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const overlayRef = useRef<OverlayPrimitive | null>(null);
  const colorRef = useRef<CandleColorPrimitive | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);

  const times = useMemo(() => candles.map((c) => c.time), [candles]);
  const timesRef = useRef<number[]>(times);
  timesRef.current = times;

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
      rightPriceScale: { borderColor: '#1f2733', scaleMargins: { top: 0.08, bottom: 0.26 } },
      timeScale: {
        borderColor: '#1f2733',
        timeVisible: true,
        secondsVisible: true,
        rightOffset: 4,
        tickMarkFormatter: (time: Time, kind: TickMarkType) => nyTick(time, kind),
      },
      localization: { timeFormatter: (time: Time) => nyCrosshair(time) },
      crosshair: {
        mode: 0,
        vertLine: { color: '#3b465c', labelBackgroundColor: '#1f2733' },
        horzLine: { color: '#3b465c', labelBackgroundColor: '#1f2733' },
      },
      autoSize: true,
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: '#0f9d76',
      downColor: '#e0414f',
      borderVisible: false,
      wickUpColor: '#0f9d76',
      wickDownColor: '#e0414f',
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
    });
    const volume = chart.addSeries(
      HistogramSeries,
      { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false },
      1,
    );
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.85, bottom: 0.02 } });
    chart.panes()[1]?.setHeight(88);

    const overlay = new OverlayPrimitive();
    series.attachPrimitive(overlay);
    const candleColor = new CandleColorPrimitive();
    series.attachPrimitive(candleColor);

    chartRef.current = chart;
    seriesRef.current = series;
    volumeRef.current = volume;
    overlayRef.current = overlay;
    colorRef.current = candleColor;

    if (onCrosshair) {
      chart.subscribeCrosshairMove((param) => {
        onCrosshair(param.time ? Number(param.time) : null);
      });
    }
    chart.subscribeClick((param) => {
      const cb = clickRef.current;
      if (!cb || !param.point || !param.time) return;
      const price = series.coordinateToPrice(param.point.y);
      if (price === null) return;
      cb({ time: Number(param.time), price });
    });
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
    const volume = volumeRef.current;
    if (!series || !volume) return;
    series.setData(
      candles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );
    volume.setData(
      candles.map((c) => ({
        time: c.time as UTCTimestamp,
        value: c.volume,
        color: c.close >= c.open ? 'rgba(15,157,118,0.35)' : 'rgba(224,65,79,0.35)',
      })),
    );
  }, [candles]);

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
      ref={containerRef}
      style={{ height, cursor: cursor || undefined }}
      className="w-full"
    />
  );
}

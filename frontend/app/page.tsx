'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ChartCanvas, { type ChartApi } from '@/components/chart/ChartCanvas';
import { ToolsHud, useDrawingTools, useInstrumentSpec } from '@/components/chart/DrawTools';
import { ChartOptionsBar, useChartOptions } from '@/components/chart/ChartOptions';
import { useChartTimeframes } from '@/components/chart/useTimeframes';
import { tfSeconds } from '@/lib/timeframes';
import IndicatorPanel, { type IndicatorState } from '@/components/indicators/IndicatorPanel';
import { api, qs } from '@/lib/api';
import { fmtFull, nyDateToTs, tsToDateInput } from '@/lib/time';
import type {
  Candle,
  CandleColor,
  IndicatorDescriptor,
  InstrumentInfo,
  Visual,
} from '@/types';

interface CandlesResponse {
  instrument: string;
  timeframe: string;
  candles: Candle[];
  first: number | null;
  last: number | null;
  hasMoreBefore: boolean;
}

const DEFAULT_INDICATORS: Record<string, IndicatorState> = {
  sessions: { enabled: true, params: {} },
  market_structure: { enabled: true, params: { swing_length: 5 } },
};

export default function ViewerPage() {
  const [instruments, setInstruments] = useState<InstrumentInfo[]>([]);
  const [descriptors, setDescriptors] = useState<IndicatorDescriptor[]>([]);
  const [instrument, setInstrument] = useState('MNQ');
  const [timeframe, setTimeframe] = useState('15s');
  const [timeframes, setTimeframes] = useState<string[]>([]);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [visuals, setVisuals] = useState<Visual[]>([]);
  const [candleColors, setCandleColors] = useState<CandleColor[]>([]);
  const [indState, setIndState] = useState<Record<string, IndicatorState>>(DEFAULT_INDICATORS);
  const [loading, setLoading] = useState(false);
  const [computing, setComputing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [crosshair, setCrosshair] = useState<number | null>(null);
  const [showOverlay, setShowOverlay] = useState(true);
  const [showColors, setShowColors] = useState(true);
  const [dateInput, setDateInput] = useState('');
  const chartApi = useRef<ChartApi | null>(null);
  const visibleRange = useRef<{ from: number; to: number } | null>(null);
  const loadingMore = useRef(false);

  // ── bootstrap ──────────────────────────────────────────────────────────
  useEffect(() => {
    (async () => {
      try {
        const [inst, inds] = await Promise.all([
          api.get<{ instruments: InstrumentInfo[] }>('/api/instruments'),
          api.get<{ indicators: IndicatorDescriptor[] }>('/api/indicators'),
        ]);
        setInstruments(inst.instruments);
        setDescriptors(inds.indicators);
      } catch (e) {
        setError(String(e));
      }
    })();
  }, []);

  const [baseSeconds, setBaseSeconds] = useState(15);
  useEffect(() => {
    (async () => {
      try {
        const r = await api.get<{ available: string[]; base?: string[] }>(
          `/api/timeframes${qs({ instrument })}`,
        );
        setTimeframes(r.available);
        const b = (r.base ?? [])[0];
        if (b) setBaseSeconds(tfSeconds(b) || 15);
      } catch {
        setTimeframes([]);
      }
    })();
  }, [instrument]);

  // the standard timeframes plus the ones created by the user
  const chartTfs = useChartTimeframes(
    timeframes.length ? timeframes : ['15s'],
    baseSeconds,
  );
  const chartTimeframes = chartTfs.list;

  const barSeconds = useMemo(() => tfSeconds(timeframe) || 15, [timeframe]);

  // ── load candles ───────────────────────────────────────────────────────
  const loadCandles = useCallback(
    async (opts: { end?: number | null; start?: number | null; limit?: number } = {}) => {
      setLoading(true);
      setError(null);
      try {
        const r = await api.get<CandlesResponse>(
          `/api/candles${qs({
            instrument,
            timeframe,
            end: opts.end ?? undefined,
            start: opts.start ?? undefined,
            limit: opts.limit ?? 3000,
          })}`,
        );
        setCandles(r.candles);
        setHasMore(Boolean(r.hasMoreBefore));
        if (r.candles.length) setDateInput(tsToDateInput(r.last as number));
      } catch (e) {
        setError(String(e));
      } finally {
        setLoading(false);
      }
    },
    [instrument, timeframe],
  );

  useEffect(() => {
    loadCandles({});
  }, [loadCandles]);

  // ── indicator computation ──────────────────────────────────────────────
  useEffect(() => {
    if (!candles.length) {
      setVisuals([]);
      setCandleColors([]);
      return;
    }
    const active = Object.entries(indState).filter(([, s]) => s.enabled);
    if (!active.length) {
      setVisuals([]);
      setCandleColors([]);
      return;
    }
    let cancelled = false;
    setComputing(true);
    const first = candles[0].time;
    const last = candles[candles.length - 1].time;
    // warm-up window so indicators are valid right at the left edge of the view
    const warmup = Math.min(first - barSeconds * 2000, first);
    api
      .post<{ visuals: Visual[]; candleColors: CandleColor[] }>('/api/indicators/calculate', {
        instrument,
        timeframe,
        start: Math.max(0, warmup),
        end: last + barSeconds,
        indicators: active.map(([id, s]) => ({ id, params: s.params })),
        visualStart: first,
        visualEnd: last + barSeconds * 4,
      })
      .then((r) => {
        if (cancelled) return;
        setVisuals(r.visuals || []);
        setCandleColors(r.candleColors || []);
      })
      .catch((e) => !cancelled && setError(String(e)))
      .finally(() => !cancelled && setComputing(false));
    return () => {
      cancelled = true;
    };
  }, [candles, indState, instrument, timeframe, barSeconds]);

  // ── progressive loading (scroll left) ──────────────────────────────────
  const onVisibleRange = useCallback(
    (range: { from: number; to: number }) => {
      visibleRange.current = range;
      if (loadingMore.current || !hasMore || !candles.length) return;
      if (range.from > candles[0].time) return;
      const first = candles[0].time;
      loadingMore.current = true;
      const previousCount = candles.length;
      api
        .get<CandlesResponse>(
          `/api/candles${qs({ instrument, timeframe, end: first - barSeconds, limit: 2000 })}`,
        )
        .then((r) => {
          if (!r.candles.length) {
            setHasMore(false);
            return;
          }
          setCandles((prev) => [...r.candles, ...prev]);
          const added = r.candles.length;
          const api2 = chartApi.current;
          if (api2) {
            setTimeout(() => {
              api2.chart.timeScale().setVisibleLogicalRange({
                from: Math.max(0, 0) + added - 0,
                to: added + previousCount,
              });
            }, 0);
          }
          setHasMore(Boolean(r.hasMoreBefore));
        })
        .catch(() => undefined)
        .finally(() => {
          loadingMore.current = false;
        });
    },
    [candles, hasMore, instrument, timeframe, barSeconds],
  );

  const jumpToDate = useCallback(() => {
    if (!dateInput) return;
    const start = nyDateToTs(dateInput);
    loadCandles({ start, limit: 3000 });
  }, [dateInput, loadCandles]);

  const spec = useInstrumentSpec(instrument);
  const drawTools = useDrawingTools(instrument, spec);
  const chartOptions = useChartOptions();
  const activeVisuals = useMemo(
    () => [...drawTools.visuals, ...visuals],
    [drawTools.visuals, visuals],
  );

  return (
    <div className="grid grid-cols-[300px_1fr] gap-4">
      <aside className="space-y-3">
        <div className="panel">
          <div className="panel-title">Market</div>
          <div className="space-y-2 p-3">
            <label className="block text-[11px] text-muted">
              Instrument
              <select
                className="input mt-1 w-full"
                value={instrument}
                onChange={(e) => setInstrument(e.target.value)}
              >
                {instruments.map((i) => (
                  <option key={i.symbol} value={i.symbol}>
                    {i.symbol} — {i.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-[11px] text-muted">
              Timeframe
              <select
                className="input mt-1 w-full"
                value={timeframe}
                onChange={(e) => setTimeframe(e.target.value)}
              >
                {chartTimeframes.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-[11px] text-muted">
              Jump to date (NY)
              <div className="mt-1 flex gap-1">
                <input
                  type="date"
                  className="input flex-1"
                  value={dateInput}
                  onChange={(e) => setDateInput(e.target.value)}
                />
                <button className="btn" onClick={jumpToDate}>
                  Go
                </button>
              </div>
            </label>
          </div>
        </div>

        <IndicatorPanel
          descriptors={descriptors}
          state={indState}
          onChange={(id, next) => setIndState((prev) => ({ ...prev, [id]: next }))}
        />

        <div className="panel">
          <div className="panel-title">Display</div>
          <div className="space-y-1 p-3 text-[11px]">
            <label className="flex items-center justify-between">
              <span className="text-muted">Indicator overlay</span>
              <input
                type="checkbox"
                checked={showOverlay}
                onChange={(e) => setShowOverlay(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
            </label>
            <label className="flex items-center justify-between">
              <span className="text-muted">Candle colours</span>
              <input
                type="checkbox"
                checked={showColors}
                onChange={(e) => setShowColors(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
            </label>
            <div className="pt-2 font-mono text-[10px] text-muted">
              {candles.length} candles
              {computing ? ' · computing…' : ''}
              {loading ? ' · loading…' : ''}
            </div>
            <div className="font-mono text-[10px] text-muted">
              crosshair: {crosshair ? fmtFull(crosshair) : '—'}
            </div>
          </div>
        </div>
      </aside>

      <section className="min-w-0">
        {error && (
          <div className="mb-2 rounded border border-bear/40 bg-bear/10 px-3 py-2 text-[12px] text-bear">
            {error}
          </div>
        )}
        <div className="panel overflow-hidden p-2">
          <ChartCanvas
            candles={candles}
            visuals={activeVisuals}
            candleColors={candleColors}
            barSeconds={barSeconds}
            height={640}
            showOverlay={showOverlay}
            showCandleColors={showColors}
            showVolume={chartOptions.options.volume}
            showGrid={chartOptions.options.grid}
            showLastPrice={chartOptions.options.lastPrice}
            showWicks={chartOptions.options.wicks}
            onCrosshair={setCrosshair}
            onVisibleRange={onVisibleRange}
            timeframes={chartTimeframes}
            timeframe={timeframe}
            onTimeframeChange={setTimeframe}
            onAddTimeframe={chartTfs.add}
            customTimeframes={chartTfs.custom}
            onRemoveTimeframe={chartTfs.remove}
            baseSeconds={baseSeconds}
            hud={
              <>
                <ToolsHud tools={drawTools} spec={spec} />
                <ChartOptionsBar
                  options={chartOptions.options}
                  onChange={chartOptions.setOption}
                  onReset={chartOptions.reset}
                />
              </>
            }
            onPointClick={drawTools.onPointClick}
            cursor={drawTools.tool ? 'crosshair' : undefined}
            drawings={drawTools.drawings}
            selectedDrawingId={drawTools.selected}
            onSelectDrawing={drawTools.tool ? undefined : drawTools.select}
            onChangeDrawing={drawTools.update}
            onReady={(a) => {
              chartApi.current = a;
            }}
          />
        </div>
      </section>
    </div>
  );
}

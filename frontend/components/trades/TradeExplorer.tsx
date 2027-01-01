'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ChartCanvas, { type ChartApi } from '@/components/chart/ChartCanvas';
import { ParamField } from '@/components/indicators/IndicatorPanel';
import { ToolsHud, useDrawingTools, useInstrumentSpec } from '@/components/chart/DrawTools';
import { ChartOptionsBar, useChartOptions } from '@/components/chart/ChartOptions';
import { useChartTimeframes } from '@/components/chart/useTimeframes';
import { tfSeconds } from '@/lib/timeframes';
import Modal from '@/components/ui/Modal';
import { api, qs } from '@/lib/api';
import { loadJson, saveJson } from '@/lib/store';
import { fmtDateTime, fmtDuration, fmtMoney, fmtNumber, fmtTime, nyDayBounds } from '@/lib/time';
import type {
  Candle,
  CandleColor,
  IndicatorDescriptor,
  Trade,
  Visual,
} from '@/types';

interface Props {
  backtestId: string;
  timeframe?: string;
  instrument?: string;
}

interface IndicatorState {
  enabled: boolean;
  params: Record<string, unknown>;
}

const TF_SECONDS: Record<string, number> = {
  '1s': 1, '5s': 5, '15s': 15, '30s': 30, '1m': 60, '3m': 180, '5m': 300,
  '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400, '1D': 86400, '1W': 604800,
};

/** Indicators drawn with a selected trade (toggle them with the ⚙ button). */
const DEFAULT_INDICATORS: Record<string, IndicatorState> = {
  sessions: { enabled: true, params: {} },
  market_structure: { enabled: false, params: { swing_length: 5 } },
  fvg: { enabled: false, params: {} },
  order_blocks: { enabled: false, params: {} },
};

type Scope = 'day' | 'around';

const IND_KEY = 'sm.tradeExplorer.indicators.v1';

export default function TradeExplorer({ backtestId, timeframe = '15s', instrument = 'MNQ' }: Props) {
  const [trades, setTrades] = useState<Trade[]>([]);
  const [index, setIndex] = useState(0);
  const [candles, setCandles] = useState<Candle[]>([]);
  const [indVisuals, setIndVisuals] = useState<Visual[]>([]);
  const [indColors, setIndColors] = useState<CandleColor[]>([]);
  // the strategy's own annotations (confirmation candle, entry/SL/TP levels,
  // session closes, sweeps, bias) saved with the backtest result
  const [stratVisuals, setStratVisuals] = useState<Visual[]>([]);
  const [descriptors, setDescriptors] = useState<IndicatorDescriptor[]>([]);
  // The indicator selection + parameters survive trade and backtest changes
  // (and reloads): they are kept in localStorage and merged over the defaults.
  const [indState, setIndState] = useState<Record<string, IndicatorState>>(() => ({
    ...DEFAULT_INDICATORS,
    ...loadJson<Record<string, IndicatorState>>(IND_KEY, {}),
  }));
  useEffect(() => {
    saveJson(IND_KEY, indState);
  }, [indState]);
  const [showIndicators, setShowIndicators] = useState(false);
  const [scope, setScope] = useState<Scope>('day');
  const [loadingTrades, setLoadingTrades] = useState(false);
  const [loadingChart, setLoadingChart] = useState(false);
  const [filterOutcome, setFilterOutcome] = useState('');
  const [filterDirection, setFilterDirection] = useState('');
  const [filterSession, setFilterSession] = useState('');
  // Every reconstructable timeframe is offered as a button on the chart, from
  // 15s (the raw data) upwards, plus the ones the user created; the backtest's
  // own timeframe is marked.
  const standardTfs = useMemo(
    () => Array.from(new Set([timeframe, '15s', '30s', '1m', '5m', '15m', '1h'])),
    [timeframe],
  );
  const [baseSeconds, setBaseSeconds] = useState(15);
  useEffect(() => {
    let dead = false;
    fetch(`/api/timeframes?instrument=${instrument}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        const b = (d?.base ?? [])[0] as string | undefined;
        if (!dead && b) setBaseSeconds(tfSeconds(b) || 15);
      })
      .catch(() => undefined);
    return () => {
      dead = true;
    };
  }, [instrument]);
  const chartTfs = useChartTimeframes(standardTfs, baseSeconds);
  const chartTimeframes = chartTfs.list;
  // Default: the chart shows the *execution* timeframe of the backtest, so the
  // candles around a trade are the very candles the engine traded.
  const [chartTf, setChartTf] = useState(timeframe);
  const [openParams, setOpenParams] = useState<string | null>(null);
  const paramsTarget = useMemo(
    () => descriptors.find((d) => d.id === openParams) ?? null,
    [descriptors, openParams],
  );
  const chartApi = useRef<ChartApi | null>(null);
  const lastScrolled = useRef<string | null>(null);

  // ── drawing tools (shared, persisted per instrument) ────────────────────
  const spec = useInstrumentSpec(instrument);
  const drawTools = useDrawingTools(instrument, spec);
  const chartOptions = useChartOptions();

  const barSeconds = TF_SECONDS[chartTf] ?? 15;

  // ── indicators catalogue ──────────────────────────────────────────────
  useEffect(() => {
    api
      .get<{ indicators: IndicatorDescriptor[] }>('/api/indicators')
      .then((r) => setDescriptors(r.indicators))
      .catch(() => undefined);
  }, []);

  // ── trades list ───────────────────────────────────────────────────────
  const loadTrades = useCallback(async () => {
    setLoadingTrades(true);
    try {
      const r = await api.get<{ trades: Trade[]; total: number }>(
        `/api/backtests/${backtestId}/trades${qs({
          outcome: filterOutcome || undefined,
          direction: filterDirection || undefined,
          session: filterSession || undefined,
          limit: 5000,
        })}`,
      );
      setTrades(r.trades);
      setIndex(0);
    } finally {
      setLoadingTrades(false);
    }
  }, [backtestId, filterOutcome, filterDirection, filterSession]);

  useEffect(() => {
    loadTrades().catch(() => undefined);
  }, [loadTrades]);

  const trade = trades[index];

  // ── candles + indicators for the selected trade ───────────────────────
  const activeIndicators = useMemo(
    () =>
      Object.entries(indState)
        .filter(([, s]) => s.enabled)
        .map(([id, s]) => ({ id, params: s.params })),
    [indState],
  );

  // the strategy annotations are loaded once per backtest
  useEffect(() => {
    let cancelled = false;
    setStratVisuals([]);
    api
      .get<{ visuals: Visual[] }>(`/api/backtests/${backtestId}/visuals?limit=20000`)
      .then((r) => {
        if (cancelled) return;
        setStratVisuals((r.visuals || []).filter((v) => v.indicatorId === 'strategy'));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [backtestId]);

  useEffect(() => {
    if (!trade) {
      setCandles([]);
      setIndVisuals([]);
      setIndColors([]);
      return;
    }
    let cancelled = false;
    setLoadingChart(true);

    const [dayStart, dayEnd] = nyDayBounds(trade.entryTime);
    const viewStart =
      scope === 'day' ? dayStart : trade.entryTime - barSeconds * 160;
    const viewEnd = scope === 'day' ? dayEnd : trade.exitTime + barSeconds * 60;
    // extra bars *before* the view so the indicators are already warm at the left edge
    const warmup = barSeconds * 1500;

    const candlesReq = api.get<{ candles: Candle[] }>(
      `/api/candles${qs({
        instrument: trade.instrument || instrument,
        timeframe: chartTf,
        start: viewStart,
        end: viewEnd,
        limit: 60000,
      })}`,
    );

    const indicatorsReq = activeIndicators.length
      ? api.post<{ visuals: Visual[]; candleColors: CandleColor[] }>(
          '/api/indicators/calculate',
          {
            instrument: trade.instrument || instrument,
            timeframe: chartTf,
            start: Math.max(0, viewStart - warmup),
            end: viewEnd,
            indicators: activeIndicators,
            visualStart: viewStart,
            visualEnd: viewEnd,
          },
        )
      : Promise.resolve({ visuals: [] as Visual[], candleColors: [] as CandleColor[] });

    Promise.all([candlesReq, indicatorsReq])
      .then(([c, i]) => {
        if (cancelled) return;
        setCandles(c.candles || []);
        setIndVisuals(i.visuals || []);
        setIndColors(i.candleColors || []);
      })
      .catch(() => {
        if (cancelled) return;
        setCandles([]);
        setIndVisuals([]);
        setIndColors([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingChart(false);
      });

    return () => {
      cancelled = true;
    };
  }, [trade, instrument, chartTf, barSeconds, scope, activeIndicators]);

  // A whole NY day only fits on screen when there are at most ~1 800 bars
  // (Lightweight Charts clamps the bar spacing at 0.5 px).  On a 15s chart the
  // day is ~5 500 bars, so we frame the trade instead of an off-screen day.
  const dayFits = 86400 / barSeconds <= 1800;

  // frame the chart once the candles are in: the whole NY day when it fits,
  // otherwise the trade itself (with the day's candles still loaded).
  const frameChart = useCallback(
    (mode: Scope) => {
      const api2 = chartApi.current;
      if (!api2 || !trade || !candles.length) return;
      if (mode === 'day' && dayFits) {
        api2.chart.timeScale().fitContent();
        return;
      }
      const idx = candles.findIndex((c) => c.time >= trade.entryTime);
      if (idx < 0) return;
      const span = mode === 'day' ? 220 : 60;
      api2.chart.timeScale().setVisibleLogicalRange({
        from: Math.max(0, idx - span),
        to: Math.min(candles.length, idx + span + 20),
      });
    },
    [candles, trade, dayFits],
  );

  useEffect(() => {
    if (!trade || !candles.length) return;
    const key = `${trade.uid ?? trade.id}:${candles.length}:${scope}:${chartTf}`;
    if (lastScrolled.current === key) return;
    lastScrolled.current = key;
    frameChart(scope);
  }, [candles, trade, scope, frameChart]);

  // ── trade overlay (entry / exit / SL / TP / liquidity) ────────────────
  const tradeVisuals = useMemo<Visual[]>(() => {
    if (!trade) return [];
    const out: Visual[] = [];
    // the sweep and the CHoCH that produced the entry are facts of the trade:
    // they are drawn whatever the indicator toggles and whatever the zoom (the
    // label primitive ignores the dense mode, unlike the indicator labels).
    const barAt = (t?: number | null) =>
      t ? candles.find((c) => c.time === t) : undefined;
    ([
      { key: 'sweep', time: trade.sweepTime, text: 'SWEEP', color: '#f0b90b' },
      { key: 'choch', time: trade.chochTime, text: 'CHoCH', color: '#a78bfa' },
    ] as const).forEach(({ key, time, text, color }) => {
      if (!time) return;
      const bar = barAt(time);
      out.push({
        id: `trade-${key}-line`,
        indicatorId: 'trades',
        type: 'verticalLine',
        time,
        startTime: time,
        availableAt: time,
        style: { color, lineWidth: 1, lineStyle: 2 },
      });
      // a short setup confirms on a bearish CHoCH -> label under the bar, a long
      // setup on a bullish one -> above it: the text stays inside the price range
      const short = trade.direction === 'short';
      const price = bar ? (short ? bar.low : bar.high) : trade.entryPrice;
      out.push({
        id: `trade-${key}`,
        indicatorId: 'trades',
        type: 'label',
        startTime: time,
        endTime: time,
        availableAt: time,
        price,
        text,
        position: short ? 'below' : 'top',
        style: { color, backgroundColor: 'rgba(10,13,18,0.9)', fontSize: 9 },
      });
    });
    // the bias locked by the sweep (session liquidity + CHoCH strategy)
    const bias = trade.meta?.bias as string | undefined;
    if (bias && trade.sweepTime) {
      const bar = barAt(trade.sweepTime);
      const long = trade.direction === 'long';
      out.push({
        id: 'trade-bias',
        indicatorId: 'trades',
        type: 'label',
        startTime: trade.sweepTime,
        endTime: trade.sweepTime,
        availableAt: trade.sweepTime,
        price: bar ? (long ? bar.low : bar.high) : trade.entryPrice,
        text: `bias ${bias}`,
        position: long ? 'bottom' : 'top',
        style: {
          color: long ? '#059669' : '#f23645',
          backgroundColor: 'rgba(10,13,18,0.9)',
          fontSize: 9,
        },
      });
    }
    out.push({
      id: 'trade-rr',
      indicatorId: 'trades',
      type: 'riskRewardBox',
      startTime: trade.entryTime,
      endTime: trade.exitTime,
      availableAt: trade.exitTime,
      point: [trade.entryTime, trade.entryPrice],
      top: trade.takeProfit,
      bottom: trade.stopLoss,
      style: {},
    });
    out.push({
      id: 'trade-entry',
      indicatorId: 'trades',
      type: 'marker',
      startTime: trade.entryTime,
      price: trade.entryPrice,
      position: trade.direction === 'long' ? 'belowBar' : 'aboveBar',
      shape: trade.direction === 'long' ? 'arrowUp' : 'arrowDown',
      text: trade.direction === 'long' ? 'LONG' : 'SHORT',
      style: { color: trade.direction === 'long' ? '#059669' : '#f23645' },
    });
    out.push({
      id: 'trade-exit',
      indicatorId: 'trades',
      type: 'marker',
      startTime: trade.exitTime,
      price: trade.exitPrice,
      position: 'aboveBar',
      shape: 'circle',
      text: trade.exitReason,
      style: { color: trade.dollars >= 0 ? '#059669' : '#f23645' },
    });
    if (trade.stopLoss) {
      out.push({
        id: 'trade-sl',
        indicatorId: 'trades',
        type: 'horizontalLine',
        startTime: trade.entryTime,
        endTime: trade.exitTime,
        price: trade.stopLoss,
        extendRight: true,
        style: { color: 'rgba(242,54,69,0.85)', lineWidth: 1, lineStyle: 2 },
        label: 'SL',
      });
    }
    if (trade.takeProfit) {
      out.push({
        id: 'trade-tp',
        indicatorId: 'trades',
        type: 'horizontalLine',
        startTime: trade.entryTime,
        endTime: trade.exitTime,
        price: trade.takeProfit,
        extendRight: true,
        style: { color: 'rgba(8,153,129,0.85)', lineWidth: 1, lineStyle: 2 },
        label: 'TP',
      });
    }
    (trade.liquidityLevels || []).forEach((lv, i) => {
      // the level is consumed by the sweep: the line stops at the trade exit
      // instead of running to the right edge of the chart forever.
      out.push({
        id: `trade-liq-${i}`,
        indicatorId: 'trades',
        type: 'horizontalLine',
        startTime: lv.sweptAt,
        endTime: trade.exitTime,
        availableAt: trade.exitTime,
        price: lv.level,
        extendRight: false,
        style: { color: 'rgba(240,185,11,0.9)', lineWidth: 2, lineStyle: 0 },
        label: `${lv.session} ${lv.side}`,
      });
    });
    return out;
  }, [trade, candles]);

  // only the annotations of the displayed window are kept
  const stratInView = useMemo(() => {
    if (!stratVisuals.length || !candles.length) return [];
    const t0 = candles[0].time;
    const t1 = candles[candles.length - 1].time;
    return stratVisuals.filter((v) => {
      const t = Number(v.startTime ?? v.availableAt ?? 0);
      return t >= t0 && t <= t1;
    });
  }, [stratVisuals, candles]);

  const visuals = useMemo(
    () => [...drawTools.visuals, ...indVisuals, ...stratInView, ...tradeVisuals],
    [drawTools.visuals, indVisuals, stratInView, tradeVisuals],
  );

  const go = (delta: number) => {
    setIndex((i) => Math.min(Math.max(0, i + delta), Math.max(0, trades.length - 1)));
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && ['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) return;
      if (drawTools.tool) return; // while a drawing tool is armed, arrows must not jump trades
      if (e.key === 'ArrowLeft') go(-1);
      if (e.key === 'ArrowRight') go(1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const enabledCount = activeIndicators.length;

  return (
    <div className="space-y-3">
      <div className="panel">
        <div className="panel-title">
          <span>Trade explorer</span>
          <div className="flex flex-wrap items-center gap-2">
            <select className="input" value={scope} onChange={(e) => setScope(e.target.value as Scope)}>
              <option value="day">Full day</option>
              <option value="around">Around trade</option>
            </select>
            <select className="input" value={filterOutcome} onChange={(e) => setFilterOutcome(e.target.value)}>
              <option value="">All</option>
              <option value="win">Winners</option>
              <option value="loss">Losers</option>
            </select>
            <select className="input" value={filterDirection} onChange={(e) => setFilterDirection(e.target.value)}>
              <option value="">Long & Short</option>
              <option value="long">Long</option>
              <option value="short">Short</option>
            </select>
            <select className="input" value={filterSession} onChange={(e) => setFilterSession(e.target.value)}>
              <option value="">All sessions</option>
              <option value="pre_market">Pre-market</option>
              <option value="or_15">OR 15m</option>
              <option value="or_30">OR 30m</option>
              <option value="asia">Asia</option>
              <option value="london">London</option>
            </select>
            <button
              className="btn"
              onClick={() => setShowIndicators((v) => !v)}
              title="Indicators displayed with the trade"
            >
              ⚙ Indicators {enabledCount ? `(${enabledCount})` : ''}
            </button>
            <span className="chip">{trades.length} trades</span>
          </div>
        </div>

        {showIndicators && (
          <div className="border-b border-line bg-panel2/40 px-3 py-2">
            <div className="grid grid-cols-1 gap-1 md:grid-cols-2 xl:grid-cols-3">
              {descriptors.map((d) => {
                const st = indState[d.id] ?? { enabled: false, params: {} };
                const overridden = Object.entries(st.params || {}).some(
                  ([k, v]) => JSON.stringify(v) !== JSON.stringify(d.params[k]?.default),
                );
                return (
                  <div
                    key={d.id}
                    className="flex items-center gap-2 rounded border border-line/50 bg-panel/40 px-2 py-1 text-[11px]"
                  >
                    <input
                      type="checkbox"
                      checked={st.enabled}
                      onChange={(e) =>
                        setIndState((p) => ({
                          ...p,
                          [d.id]: { ...st, enabled: e.target.checked },
                        }))
                      }
                      className="h-3.5 w-3.5 accent-emerald-400"
                    />
                    <span className={`flex-1 truncate ${st.enabled ? 'text-ink' : 'text-muted'}`}>
                      {d.name}
                    </span>
                    {overridden && <span className="chip">modified</span>}
                    <button
                      type="button"
                      className="btn px-2 py-0.5 text-[10px]"
                      title="Edit parameters"
                      onClick={() => setOpenParams(d.id)}
                    >
                      ⚙ Params
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {paramsTarget && (
          <Modal
            title={`${paramsTarget.name} — parameters`}
            subtitle={`${paramsTarget.id} · v${paramsTarget.version}${
              paramsTarget.description ? ` · ${paramsTarget.description}` : ''
            }`}
            onClose={() => setOpenParams(null)}
            width={620}
            footer={
              <>
                <button
                  type="button"
                  className="btn"
                  disabled={
                    !Object.entries(indState[paramsTarget.id]?.params || {}).length
                  }
                  onClick={() =>
                    setIndState((p) => ({
                      ...p,
                      [paramsTarget.id]: {
                        enabled: p[paramsTarget.id]?.enabled ?? false,
                        params: {},
                      },
                    }))
                  }
                >
                  Reset to defaults
                </button>
                <span className="ml-auto text-[10px] text-muted">
                  Changes apply to the chart immediately
                </span>
              </>
            }
          >
            {Object.keys(paramsTarget.params).length === 0 ? (
              <div className="text-[11px] text-muted">This indicator has no parameter.</div>
            ) : (
              <div className="grid grid-cols-1 gap-x-4 md:grid-cols-2">
                {Object.entries(paramsTarget.params).map(([name, spec]) => {
                  const st = indState[paramsTarget.id] ?? { enabled: false, params: {} };
                  const value = st.params?.[name] ?? spec.default;
                  return (
                    <ParamField
                      key={name}
                      name={name}
                      spec={spec}
                      value={value}
                      onChange={(v) =>
                        setIndState((p) => ({
                          ...p,
                          [paramsTarget.id]: {
                            enabled: p[paramsTarget.id]?.enabled ?? false,
                            params: { ...(p[paramsTarget.id]?.params || {}), [name]: v },
                          },
                        }))
                      }
                    />
                  );
                })}
              </div>
            )}
          </Modal>
        )}

        <div className="grid grid-cols-[340px_1fr]">
          <div className="max-h-[620px] overflow-y-auto border-r border-line">
            {loadingTrades && <div className="p-3 text-[11px] text-muted">Loading…</div>}
            {trades.map((t, i) => (
              <button
                key={t.uid ?? `${t.id}-${i}`}
                title={t.uid}
                onClick={() => setIndex(i)}
                className={`flex w-full items-center justify-between gap-2 border-b border-line/40 px-3 py-1.5 text-left text-[11px] transition ${
                  i === index ? 'bg-accent/10' : 'hover:bg-panel2/60'
                }`}
              >
                <span className="font-mono text-muted">{fmtDateTime(t.entryTime)}</span>
                <span className={`badge ${t.direction === 'long' ? 'badge-long' : 'badge-short'}`}>
                  {t.direction === 'long' ? 'L' : 'S'}
                </span>
                <span className="font-mono text-muted">{t.session ?? '—'}</span>
                <span className={`font-mono ${t.dollars >= 0 ? 'text-bull' : 'text-bear'}`}>
                  {fmtMoney(t.dollars)}
                </span>
                <span className="font-mono text-[10px] text-muted">{t.rMultiple.toFixed(2)}R</span>
              </button>
            ))}
          </div>
          <div className="p-2">
            <ChartCanvas
              candles={candles}
              visuals={visuals}
              candleColors={indColors}
              barSeconds={barSeconds}
              height={520}
              showCandleColors={indColors.length > 0}
              showVolume={chartOptions.options.volume}
              showGrid={chartOptions.options.grid}
              showLastPrice={chartOptions.options.lastPrice}
              showWicks={chartOptions.options.wicks}
              onReady={(a) => {
                chartApi.current = a;
              }}
              onPointClick={drawTools.onPointClick}
              cursor={drawTools.tool ? 'crosshair' : undefined}
              drawings={drawTools.drawings}
              selectedDrawingId={drawTools.selected}
              onSelectDrawing={drawTools.tool ? undefined : drawTools.select}
              onChangeDrawing={drawTools.update}
              timeframes={chartTimeframes}
              timeframe={chartTf}
              execTimeframe={timeframe}
              onTimeframeChange={setChartTf}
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
            />
            <div className="mt-1 flex items-center gap-2">
              <button className="btn" onClick={() => go(-1)} disabled={index <= 0}>
                ← Previous
              </button>
              <button className="btn" onClick={() => go(1)} disabled={index >= trades.length - 1}>
                Next →
              </button>
              <span className="chip">
                {trades.length ? index + 1 : 0} / {trades.length}
              </span>
              <span className="chip">
                {candles.length} candles · {chartTf}
                {chartTf === timeframe ? ' (exec)' : ''} ·{' '}
                {scope === 'day' ? (dayFits ? 'full NY day' : 'trade (day too wide)') : 'around trade'}
              </span>
              <button
                className="btn"
                onClick={() => frameChart('day')}
                title="Show the complete New York day"
              >
                ⤢ Full day
              </button>
              <button
                className="btn"
                onClick={() => frameChart('around')}
                title="Zoom on the trade"
              >
                ◎ Trade
              </button>
              {loadingChart && <span className="chip">loading…</span>}
              <span className="ml-auto text-[10px] text-muted">← / → keys</span>
            </div>
          </div>
        </div>
      </div>

      {trade && (
        <div className="panel">
          <div className="panel-title">
            <span>
              Trade #{trade.id}
              <span className="ml-2 font-mono text-[10px] text-muted">{trade.uid}</span>
            </span>
            <span className={`font-mono ${trade.dollars >= 0 ? 'text-bull' : 'text-bear'}`}>
              {fmtMoney(trade.dollars)} · {trade.rMultiple.toFixed(2)}R
            </span>
          </div>
          <div className="grid grid-cols-2 gap-x-6 gap-y-1 p-3 text-[11px] md:grid-cols-4">
            <Field label="Direction" value={trade.direction} />
            <Field label="Session" value={trade.session ?? '—'} />
            <Field label="Entry" value={`${trade.entryPrice.toFixed(2)} @ ${fmtTime(trade.entryTime)}`} />
            <Field label="Exit" value={`${trade.exitPrice.toFixed(2)} @ ${fmtTime(trade.exitTime)}`} />
            <Field label="Stop loss" value={trade.stopLoss?.toFixed(2) ?? '—'} />
            <Field label="Take profit" value={trade.takeProfit?.toFixed(2) ?? '—'} />
            <Field label="Points" value={fmtNumber(trade.points, 2)} />
            <Field label="Gross" value={fmtMoney(trade.grossDollars)} />
            <Field label="Commission" value={fmtMoney(trade.commission)} />
            <Field label="MAE / MFE" value={`${trade.maePoints.toFixed(2)} / ${trade.mfePoints.toFixed(2)}`} />
            <Field label="Duration" value={fmtDuration(trade.durationSeconds)} />
            <Field label="Exit reason" value={trade.exitReason} />
            <Field label="Sweep" value={trade.sweepTime ? fmtTime(trade.sweepTime) : '—'} />
            <Field label="CHoCH" value={trade.chochTime ? fmtTime(trade.chochTime) : '—'} />
            <div className="col-span-2 md:col-span-4">
              <span className="text-muted">Liquidity taken: </span>
              {(trade.liquidityLevels || []).length
                ? trade.liquidityLevels
                    .map((l) => `${l.session} ${l.side} @ ${l.level.toFixed(2)}`)
                    .join(' · ')
                : '—'}
            </div>
            <div className="col-span-2 text-muted md:col-span-4">{trade.entryReason}</div>
            {(trade.exits || []).length > 0 && (
              <div className="col-span-2 md:col-span-4">
                <div className="mb-1 mt-1 text-[10px] uppercase tracking-wider text-muted">
                  Execution timeline
                </div>
                <table className="w-full text-[11px]">
                  <thead>
                    <tr className="text-muted">
                      <th className="text-left font-normal">time</th>
                      <th className="text-right font-normal">price</th>
                      <th className="text-right font-normal">qty</th>
                      <th className="text-left font-normal">reason</th>
                      <th className="text-right font-normal">net $</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(trade.exits || []).map((e, i) => (
                      <tr key={i} className="border-t border-line/40 font-mono">
                        <td>{fmtTime(e.time)}</td>
                        <td className="text-right">{e.price.toFixed(2)}</td>
                        <td className="text-right">{e.qty}</td>
                        <td>{e.reason}</td>
                        <td className={`text-right ${e.net >= 0 ? 'text-bull' : 'text-bear'}`}>
                          {fmtMoney(e.net)}
                        </td>
                      </tr>
                    ))}
                    {trade.breakEvenTime ? (
                      <tr className="border-t border-line/40 font-mono text-muted">
                        <td>{fmtTime(trade.breakEvenTime)}</td>
                        <td className="text-right">{trade.breakEvenPrice?.toFixed(2) ?? '—'}</td>
                        <td className="text-right">—</td>
                        <td>break even</td>
                        <td className="text-right">—</td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-2 border-b border-line/40 py-0.5">
      <span className="text-muted">{label}</span>
      <span className="font-mono">{value}</span>
    </div>
  );
}

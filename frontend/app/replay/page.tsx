'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import ChartCanvas from '@/components/chart/ChartCanvas';
import { ToolsHud, useDrawingTools, useInstrumentSpec } from '@/components/chart/DrawTools';
import { ChartOptionsBar, useChartOptions } from '@/components/chart/ChartOptions';
import { useChartTimeframes } from '@/components/chart/useTimeframes';
import { tfSeconds } from '@/lib/timeframes';
import { api, qs } from '@/lib/api';
import { fmtFull, nyDateToTs } from '@/lib/time';
import type { Candle, CandleColor, IndicatorDescriptor, Visual } from '@/types';

interface ReplayState {
  id: string;
  instrument: string;
  timeframe: string;
  cursor: number;
  totalBars: number;
  now: number;
  finished: boolean;
  candles: Candle[];
  visuals: Visual[];
  candleColors: CandleColor[];
  position: Record<string, unknown> | null;
  equity: number | null;
  bars?: Candle[];
}

const SPEEDS = [1, 2, 5, 10, 30, 100];

export default function ReplayPage() {
  const [descriptors, setDescriptors] = useState<IndicatorDescriptor[]>([]);
  const [strategies, setStrategies] = useState<{ id: string; name: string }[]>([]);
  const [instrument, setInstrument] = useState('MNQ');
  const [timeframe, setTimeframe] = useState('15s');
  const [date, setDate] = useState('');
  const [enabled, setEnabled] = useState<Record<string, boolean>>({
    sessions: true,
    market_structure: true,
  });
  const [strategyId, setStrategyId] = useState('');
  const [state, setState] = useState<ReplayState | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    (async () => {
      const [i, s] = await Promise.all([
        api.get<{ indicators: IndicatorDescriptor[] }>('/api/indicators'),
        api.get<{ strategies: { id: string; name: string }[] }>('/api/strategies'),
      ]);
      setDescriptors(i.indicators);
      setStrategies(s.strategies);
    })().catch((e) => setError(String(e)));
  }, []);

  const create = async () => {
    setError(null);
    setBusy(true);
    setPlaying(false);
    try {
      const start = date ? nyDateToTs(date) : Math.floor(Date.now() / 1000) - 86400 * 2;
      const body = {
        instrument,
        timeframe,
        start,
        end: start + 86400 * 3,
        indicators: Object.entries(enabled)
          .filter(([, v]) => v)
          .map(([id]) => ({ id, params: {} })),
        strategyId: strategyId || null,
        strategyParams: {},
        candles: 5000,
      };
      const r = await api.post<ReplayState>('/api/replay', body);
      setState(r);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const step = useCallback(
    async (n = 1) => {
      if (!state) return;
      try {
        const r = await api.post<ReplayState>(`/api/replay/${state.id}/step`, { steps: n });
        setState(r);
        if (r.finished) setPlaying(false);
      } catch (e) {
        setError(String(e));
        setPlaying(false);
      }
    },
    [state],
  );

  useEffect(() => {
    if (!playing || !state) return;
    const delay = Math.max(16, 1000 / speed);
    timer.current = setTimeout(() => {
      step(speed >= 30 ? Math.ceil(speed / 10) : 1).catch(() => undefined);
    }, delay);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [playing, state, speed, step]);

  const reset = async () => {
    if (!state) return;
    const r = await api.post<ReplayState>(`/api/replay/${state.id}/reset`, {});
    setState(r);
    setPlaying(false);
  };

  const barSeconds = tfSeconds(timeframe) || 15;
  const chartTfs = useChartTimeframes(['15s', '30s', '1m', '5m', '15m', '1h'], 15);
  const spec = useInstrumentSpec(instrument);
  const drawTools = useDrawingTools(instrument, spec);
  const chartOptions = useChartOptions();

  return (
    <div className="grid grid-cols-[320px_1fr] gap-4">
      <aside className="space-y-3">
        <div className="panel">
          <div className="panel-title">Replay setup</div>
          <div className="space-y-2 p-3">
            <label className="block text-[11px] text-muted">
              Instrument
              <input className="input mt-1 w-full" value={instrument} onChange={(e) => setInstrument(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              Timeframe
              <input className="input mt-1 w-full" value={timeframe} onChange={(e) => setTimeframe(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              Start date (New York)
              <input type="date" className="input mt-1 w-full" value={date} onChange={(e) => setDate(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              Auto strategy (optional)
              <select className="input mt-1 w-full" value={strategyId} onChange={(e) => setStrategyId(e.target.value)}>
                <option value="">None (manual)</option>
                {strategies.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="pt-1">
              <div className="mb-1 text-[11px] text-muted">Indicators</div>
              <div className="max-h-[220px] space-y-1 overflow-y-auto">
                {descriptors.map((d) => (
                  <label key={d.id} className="flex items-center gap-2 text-[11px]">
                    <input
                      type="checkbox"
                      checked={Boolean(enabled[d.id])}
                      onChange={(e) => setEnabled((p) => ({ ...p, [d.id]: e.target.checked }))}
                      className="h-3.5 w-3.5 accent-emerald-400"
                    />
                    {d.name}
                  </label>
                ))}
              </div>
            </div>
            <button className="btn-primary w-full" onClick={create} disabled={busy}>
              {busy ? 'Loading…' : state ? 'Reload replay' : 'Start replay'}
            </button>
          </div>
        </div>

        {state && (
          <div className="panel">
            <div className="panel-title">Controls</div>
            <div className="space-y-2 p-3">
              <div className="flex gap-2">
                <button className="btn flex-1" onClick={() => setPlaying((p) => !p)}>
                  {playing ? '⏸ Pause' : '▶ Play'}
                </button>
                <button className="btn flex-1" onClick={() => step(1)}>
                  ⏭ Step
                </button>
                <button className="btn" onClick={() => step(20)}>
                  ⏩ 20
                </button>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[11px] text-muted">Speed</span>
                <select className="input flex-1" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                  {SPEEDS.map((s) => (
                    <option key={s} value={s}>
                      {s} bars/s
                    </option>
                  ))}
                </select>
                <button className="btn" onClick={reset}>
                  Reset
                </button>
              </div>
              <div className="font-mono text-[10px] text-muted">
                cursor {state.cursor} / {state.totalBars}
                <br />
                clock {fmtFull(state.now)}
                <br />
                equity {state.equity ?? '—'}
              </div>
              {state.position && (
                <div className="rounded border border-accent/40 bg-accent/10 p-2 font-mono text-[10px]">
                  {JSON.stringify(state.position)}
                </div>
              )}
            </div>
          </div>
        )}
      </aside>

      <section className="min-w-0 space-y-3">
        {error && (
          <div className="rounded border border-bear/40 bg-bear/10 px-3 py-2 text-[12px] text-bear">
            {error}
          </div>
        )}
        <div className="panel overflow-hidden p-2">
          <ChartCanvas
            candles={state?.candles ?? []}
            visuals={[...drawTools.visuals, ...(state?.visuals ?? [])]}
            candleColors={state?.candleColors ?? []}
            barSeconds={barSeconds}
            height={620}
            now={state?.now ?? null}
            showVolume={chartOptions.options.volume}
            showGrid={chartOptions.options.grid}
            showLastPrice={chartOptions.options.lastPrice}
            showWicks={chartOptions.options.wicks}
            onPointClick={drawTools.onPointClick}
            cursor={drawTools.tool ? 'crosshair' : undefined}
            drawings={drawTools.drawings}
            selectedDrawingId={drawTools.selected}
            onSelectDrawing={drawTools.tool ? undefined : drawTools.select}
            onChangeDrawing={drawTools.update}
            timeframes={chartTfs.list}
            timeframe={timeframe}
            onTimeframeChange={setTimeframe}
            onAddTimeframe={chartTfs.add}
            customTimeframes={chartTfs.custom}
            onRemoveTimeframe={chartTfs.remove}
            baseSeconds={15}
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
        </div>
        {state && !state.candles.length && (
          <div className="text-[12px] text-muted">Replay loaded — press Play or Step.</div>
        )}
      </section>
    </div>
  );
}

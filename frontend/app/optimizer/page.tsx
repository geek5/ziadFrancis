'use client';

import { useEffect, useMemo, useState } from 'react';
import { api } from '@/lib/api';
import { fmtMoney, fmtNumber, fmtPct } from '@/lib/time';
import type { StrategyDescriptor } from '@/types';

interface OptRun {
  params: Record<string, unknown>;
  metric: number;
  inSample?: Record<string, number | null>;
  outOfSample?: Record<string, number | null>;
  oosMetric?: number;
  error?: string;
}

interface OptResult {
  metric: string;
  combinations: number;
  completed: number;
  runs: OptRun[];
  errors: { params: Record<string, unknown>; error: string }[];
  durationSeconds: number;
  heatmap?: { xLabel?: string | null; yLabel?: string | null; cells: { x: unknown; y: unknown; value: number }[] };
  inSampleVsOutOfSample?: { rows: Record<string, unknown>[]; degradedCount: number; note: string };
  walkForward?: { folds: Record<string, unknown>[]; note?: string; error?: string };
  monteCarlo?: Record<string, number | string>;
  costSensitivity?: Record<string, unknown>[];
  warnings?: string[];
}

interface OptEntry {
  id: string;
  status: string;
  progress: number;
  error?: string | null;
  result?: OptResult | null;
}

const METRICS = ['netProfit', 'profitFactor', 'expectancy', 'avgR', 'sharpe', 'winRate', 'maxDrawdown', 'trades'];

/** YYYY-MM-DD for `days` ago (default window keeps an optimization tractable). */
function defaultDate(daysAgo: number): string {
  const d = new Date(Date.now() + daysAgo * 86400 * 1000);
  return d.toISOString().slice(0, 10);
}

export default function OptimizerPage() {
  const [strategies, setStrategies] = useState<StrategyDescriptor[]>([]);
  const [strategyId, setStrategyId] = useState('session_liquidity');
  const [instrument, setInstrument] = useState('MNQ');
  const [timeframe, setTimeframe] = useState('15s');
  const [startDate, setStartDate] = useState(() => defaultDate(-31));
  const [endDate, setEndDate] = useState(() => defaultDate(0));
  const [gridText, setGridText] = useState('{"risk_reward":[1,1.5,2],"confirmation":["choch","cisd"]}');
  const [baseText, setBaseText] = useState('{}');
  const [metric, setMetric] = useState('netProfit');
  const [split, setSplit] = useState(true);
  const [walkForward, setWalkForward] = useState(false);
  const [monteCarlo, setMonteCarlo] = useState(false);
  const [costSensitivity, setCostSensitivity] = useState(false);
  const [entry, setEntry] = useState<OptEntry | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<{ strategies: StrategyDescriptor[] }>('/api/strategies')
      .then((r) => setStrategies(r.strategies))
      .catch((e) => setError(String(e)));
  }, []);

  // poll the job
  useEffect(() => {
    if (!entry || entry.status === 'done' || entry.status === 'error' || entry.status === 'cancelled') return;
    const t = setTimeout(async () => {
      try {
        const r = await api.get<OptEntry>(`/api/optimizations/${entry.id}`);
        setEntry(r);
      } catch {
        /* keep polling */
      }
    }, 900);
    return () => clearTimeout(t);
  }, [entry]);

  const run = async () => {
    setError(null);
    let grid: Record<string, unknown[]>;
    let base: Record<string, unknown>;
    try {
      grid = JSON.parse(gridText);
      base = JSON.parse(baseText);
    } catch (e) {
      setError(`Invalid JSON: ${String(e)}`);
      return;
    }
    try {
      const body = {
        instrument,
        timeframe,
        start: startDate ? Math.floor(new Date(`${startDate}T00:00:00Z`).getTime() / 1000) : null,
        end: endDate ? Math.floor(new Date(`${endDate}T00:00:00Z`).getTime() / 1000) : null,
        strategyId,
        baseParams: base,
        grid,
        metric,
        inSampleSplit: split ? 0.7 : null,
        walkForward: walkForward ? { windows: 4, trainRatio: 0.7 } : null,
        monteCarloRuns: monteCarlo ? 200 : null,
        costSensitivity,
      };
      const r = await api.post<{ id: string }>('/api/optimizations', body);
      setEntry({ id: r.id, status: 'running', progress: 0 });
    } catch (e) {
      setError(String(e));
    }
  };

  const results = entry?.result;
  const runs = results?.runs ?? [];
  const best = runs[0];

  const heat = useMemo(() => {
    const h = results?.heatmap;
    if (!h || !h.cells?.length || !h.xLabel || !h.yLabel) return null;
    const xs = Array.from(new Set(h.cells.map((c) => String(c.x))));
    const ys = Array.from(new Set(h.cells.map((c) => String(c.y))));
    const values = h.cells.map((c) => c.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    return { xs, ys, cells: h.cells, min, max };
  }, [results]);

  return (
    <div className="space-y-4">
      <div className="panel">
        <div className="panel-title">
          <span>Parameter optimization</span>
          {entry && <span className="chip">{entry.status} · {Math.round(entry.progress)}%</span>}
        </div>
        <div className="grid grid-cols-1 gap-3 p-3 md:grid-cols-4">
          <label className="block text-[11px] text-muted">
            Strategy
            <select className="input mt-1 w-full" value={strategyId} onChange={(e) => setStrategyId(e.target.value)}>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-[11px] text-muted">
            Instrument
            <input className="input mt-1 w-full" value={instrument} onChange={(e) => setInstrument(e.target.value)} />
          </label>
          <label className="block text-[11px] text-muted">
            Timeframe
            <input className="input mt-1 w-full" value={timeframe} onChange={(e) => setTimeframe(e.target.value)} />
          </label>
          <label className="block text-[11px] text-muted">
            Metric
            <select className="input mt-1 w-full" value={metric} onChange={(e) => setMetric(e.target.value)}>
              {METRICS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-[11px] text-muted">
            Start
            <input type="date" className="input mt-1 w-full" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
          </label>
          <label className="block text-[11px] text-muted">
            End
            <input type="date" className="input mt-1 w-full" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
          </label>
          <label className="block text-[11px] text-muted md:col-span-2">
            Base params (JSON)
            <input className="input mt-1 w-full font-mono text-[11px]" value={baseText} onChange={(e) => setBaseText(e.target.value)} />
          </label>
          <label className="block text-[11px] text-muted md:col-span-4">
            Grid (JSON: param → list of values)
            <textarea
              className="input mt-1 h-20 w-full font-mono text-[11px]"
              value={gridText}
              onChange={(e) => setGridText(e.target.value)}
            />
          </label>
          <div className="flex flex-wrap items-center gap-4 md:col-span-4">
            <label className="flex items-center gap-1 text-[11px] text-muted">
              <input type="checkbox" checked={split} onChange={(e) => setSplit(e.target.checked)} className="h-3.5 w-3.5 accent-emerald-400" />
              In-sample / out-of-sample (70/30)
            </label>
            <label className="flex items-center gap-1 text-[11px] text-muted">
              <input type="checkbox" checked={walkForward} onChange={(e) => setWalkForward(e.target.checked)} className="h-3.5 w-3.5 accent-emerald-400" />
              Walk-forward
            </label>
            <label className="flex items-center gap-1 text-[11px] text-muted">
              <input type="checkbox" checked={monteCarlo} onChange={(e) => setMonteCarlo(e.target.checked)} className="h-3.5 w-3.5 accent-emerald-400" />
              Monte-Carlo
            </label>
            <label className="flex items-center gap-1 text-[11px] text-muted">
              <input type="checkbox" checked={costSensitivity} onChange={(e) => setCostSensitivity(e.target.checked)} className="h-3.5 w-3.5 accent-emerald-400" />
              Cost sensitivity
            </label>
            <button className="btn-primary ml-auto" onClick={run} disabled={entry?.status === 'running'}>
              {entry?.status === 'running' ? 'Optimizing…' : 'Run optimization'}
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded border border-bear/40 bg-bear/10 px-3 py-2 text-[12px] text-bear">{error}</div>
      )}
      {entry?.error && (
        <div className="rounded border border-bear/40 bg-bear/10 px-3 py-2 text-[12px] text-bear">
          {entry.error}
        </div>
      )}

      {results && (
        <>
          {results.warnings && results.warnings.length > 0 && (
            <div className="rounded border border-warn/40 bg-warn/10 px-3 py-2 text-[11px] text-warn">
              {results.warnings.map((w, i) => (
                <div key={i}>⚠ {w}</div>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 xl:grid-cols-[2fr_1fr]">
            <div className="panel overflow-hidden">
              <div className="panel-title">
                <span>Results ({results.completed}/{results.combinations})</span>
                <span className="chip">{results.durationSeconds}s</span>
              </div>
              <div className="max-h-[520px] overflow-y-auto">
                <table className="w-full text-[11px]">
                  <thead className="sticky top-0 bg-panel text-left text-[10px] uppercase text-muted">
                    <tr>
                      <th className="px-2 py-1">#</th>
                      <th className="px-2 py-1">Params</th>
                      <th className="px-2 py-1 text-right">Trades</th>
                      <th className="px-2 py-1 text-right">Net</th>
                      <th className="px-2 py-1 text-right">PF</th>
                      <th className="px-2 py-1 text-right">Win%</th>
                      <th className="px-2 py-1 text-right">MaxDD</th>
                      {split && <th className="px-2 py-1 text-right">OOS net</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {runs.slice(0, 300).map((r, i) => {
                      const ins = r.inSample ?? {};
                      return (
                        <tr key={i} className="border-b border-line/40 hover:bg-panel2/50">
                          <td className="px-2 py-1 font-mono text-muted">{i + 1}</td>
                          <td className="px-2 py-1 font-mono">
                            {Object.entries(r.params).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(' ')}
                          </td>
                          <td className="px-2 py-1 text-right font-mono">{String(ins.trades ?? '—')}</td>
                          <td className={`px-2 py-1 text-right font-mono ${(ins.netProfit ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtMoney(ins.netProfit as number | undefined)}
                          </td>
                          <td className="px-2 py-1 text-right font-mono">
                            {ins.profitFactor === null || ins.profitFactor === undefined
                              ? '—'
                              : fmtNumber(ins.profitFactor as number)}
                          </td>
                          <td className="px-2 py-1 text-right font-mono">{fmtPct(ins.winRate as number | undefined, 0)}</td>
                          <td className="px-2 py-1 text-right font-mono text-muted">
                            {fmtMoney(ins.maxDrawdown as number | undefined)}
                          </td>
                          {split && (
                            <td className={`px-2 py-1 text-right font-mono ${
                              (r.outOfSample?.netProfit ?? 0) >= 0 ? 'text-bull' : 'text-bear'
                            }`}>
                              {fmtMoney(r.outOfSample?.netProfit as number | undefined)}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="space-y-3">
              {heat && (
                <div className="panel">
                  <div className="panel-title">
                    <span>Heatmap {heat.xs.length}×{heat.ys.length}</span>
                    <span className="text-[10px] text-muted">
                      {results.heatmap?.yLabel} ↓ vs {results.heatmap?.xLabel} →
                    </span>
                  </div>
                  <div className="overflow-x-auto p-2">
                    <table className="text-[10px]">
                      <tbody>
                        {heat.ys.map((y) => (
                          <tr key={y}>
                            <td className="pr-1 font-mono text-muted">{y}</td>
                            {heat.xs.map((x) => {
                              const cell = heat.cells.find((c) => String(c.x) === x && String(c.y) === y);
                              const v = cell?.value ?? 0;
                              const t = heat.max === heat.min ? 0.5 : (v - heat.min) / (heat.max - heat.min);
                              const bg = `rgba(8,153,129,${0.08 + t * 0.55})`;
                              return (
                                <td
                                  key={x}
                                  style={{ background: bg }}
                                  className="w-14 px-1 py-0.5 text-center font-mono text-[9px]"
                                  title={`${x} / ${y} = ${v}`}
                                >
                                  {Math.round(v)}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {best && (
                <div className="panel">
                  <div className="panel-title">Best combination</div>
                  <div className="p-3 font-mono text-[11px]">
                    {Object.entries(best.params).map(([k, v]) => (
                      <div key={k}>
                        <span className="text-muted">{k}:</span> {JSON.stringify(v)}
                      </div>
                    ))}
                    <div className="mt-2 text-muted">{results.metric}: {fmtNumber(best.metric, 2)}</div>
                  </div>
                </div>
              )}

              {results.inSampleVsOutOfSample && (
                <div className="panel">
                  <div className="panel-title">
                    <span>IS vs OOS</span>
                    <span className="chip">{results.inSampleVsOutOfSample.degradedCount} degraded</span>
                  </div>
                  <p className="px-3 py-2 text-[10px] text-muted">{results.inSampleVsOutOfSample.note}</p>
                </div>
              )}

              {results.monteCarlo && (
                <div className="panel">
                  <div className="panel-title">Monte-Carlo</div>
                  <div className="grid grid-cols-2 gap-2 p-3 font-mono text-[11px]">
                    {Object.entries(results.monteCarlo).map(([k, v]) => (
                      <div key={k} className="rounded border border-line p-1.5">
                        <div className="text-[9px] uppercase text-muted">{k}</div>
                        <div>{String(v)}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {results.costSensitivity && (
                <div className="panel">
                  <div className="panel-title">Cost sensitivity</div>
                  <table className="w-full text-[11px]">
                    <tbody>
                      {results.costSensitivity.map((c, i) => (
                        <tr key={i} className="border-b border-line/40">
                          <td className="px-2 py-1 font-mono">{String(c.scenario)}</td>
                          <td className="px-2 py-1 text-right font-mono">
                            {fmtMoney(c.netProfit as number | undefined)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {results.walkForward?.folds && (
                <div className="panel">
                  <div className="panel-title">Walk-forward</div>
                  <table className="w-full text-[11px]">
                    <tbody>
                      {results.walkForward.folds.map((f, i) => (
                        <tr key={i} className="border-b border-line/40">
                          <td className="px-2 py-1 font-mono">fold {String(f.fold)}</td>
                          <td className="px-2 py-1 text-right font-mono text-muted">
                            train {fmtNumber(f.trainMetric as number)}
                          </td>
                          <td className="px-2 py-1 text-right font-mono">test {fmtNumber(f.testMetric as number)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

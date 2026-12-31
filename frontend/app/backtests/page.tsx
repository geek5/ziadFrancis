'use client';

import Link from 'next/link';
import { useEffect, useMemo, useState } from 'react';
import BacktestInfoModal from '@/components/backtests/BacktestInfoModal';
import { api, qs } from '@/lib/api';
import { fmtDateTime, fmtMoney, fmtPct } from '@/lib/time';
import type { BacktestSummary, StrategyDescriptor } from '@/types';

/** short "k v" summary of the run parameters (RR, swing length, …) */
function paramsLabel(b: BacktestSummary): string {
  const p = b.strategyParams || {};
  const parts = Object.entries(p)
    .filter(([, v]) => v !== null && v !== undefined && v !== '' && !Array.isArray(v))
    .map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`);
  return parts.length ? parts.join(' · ') : 'default';
}

interface JobInfo {
  id: string;
  status: string;
  progress: number;
  error?: string | null;
  resultId?: string | null;
}

export default function BacktestsPage() {
  const [strategies, setStrategies] = useState<StrategyDescriptor[]>([]);
  const [list, setList] = useState<BacktestSummary[]>([]);
  const [jobs, setJobs] = useState<JobInfo[]>([]);
  const [strategyId, setStrategyId] = useState('session_liquidity');
  const [instrument, setInstrument] = useState('MNQ');
  const [timeframe, setTimeframe] = useState('15s');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [balance, setBalance] = useState(10000);
  const [commission, setCommission] = useState<number | ''>('');
  const [slippage, setSlippage] = useState<number | ''>('');
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [infoId, setInfoId] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const copyLink = (id: string) => {
    navigator.clipboard?.writeText(`${window.location.origin}/trades?backtest=${id}`).then(
      () => {
        setCopied(id);
        window.setTimeout(() => setCopied((c) => (c === id ? null : c)), 1500);
      },
      () => undefined,
    );
  };

  const descriptor = useMemo(
    () => strategies.find((s) => s.id === strategyId),
    [strategies, strategyId],
  );

  const refresh = async () => {
    const r = await api.get<{ backtests: BacktestSummary[]; jobs: JobInfo[] }>('/api/backtests');
    setList(r.backtests);
    setJobs(r.jobs.filter((j) => j.status === 'running' || j.status === 'queued'));
  };

  useEffect(() => {
    (async () => {
      try {
        const [s, r] = await Promise.all([
          api.get<{ strategies: StrategyDescriptor[] }>('/api/strategies'),
          api.get<{ backtests: BacktestSummary[]; jobs: JobInfo[] }>('/api/backtests'),
        ]);
        setStrategies(s.strategies);
        setList(r.backtests);
        setJobs(r.jobs);
      } catch (e) {
        setError(String(e));
      }
    })();
  }, []);

  useEffect(() => {
    const t = setInterval(() => {
      refresh().catch(() => undefined);
    }, 2500);
    return () => clearInterval(t);
  }, []);

  const run = async () => {
    setError(null);
    try {
      const body = {
        instrument,
        timeframe,
        start: startDate ? Math.floor(Number(new Date(`${startDate}T00:00:00-04:00`)) / 1000) : null,
        end: endDate ? Math.floor(Number(new Date(`${endDate}T00:00:00-04:00`)) / 1000) : null,
        strategyId,
        strategyParams: params,
        execution: {
          initial_balance: balance,
          commission_per_contract: commission === '' ? null : Number(commission),
          slippage_ticks: slippage === '' ? null : Number(slippage),
        },
      };
      const r = await api.post<JobInfo>('/api/backtests', body);
      setRunning(r.id);
    } catch (e) {
      setError(String(e));
    }
  };

  return (
    <div className="grid grid-cols-[340px_1fr] gap-4">
      <div className="panel h-fit">
        <div className="panel-title">Run a backtest</div>
        <div className="space-y-2 p-3">
          <label className="block text-[11px] text-muted">
            Strategy
            <select
              className="input mt-1 w-full"
              value={strategyId}
              onChange={(e) => {
                setStrategyId(e.target.value);
                setParams({});
              }}
            >
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          {descriptor?.description && (
            <p className="text-[10px] leading-snug text-muted">{descriptor.description}</p>
          )}
          <div className="grid grid-cols-2 gap-2">
            <label className="block text-[11px] text-muted">
              Instrument
              <input className="input mt-1 w-full" value={instrument} onChange={(e) => setInstrument(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              Timeframe
              <input className="input mt-1 w-full" value={timeframe} onChange={(e) => setTimeframe(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              Start (NY date)
              <input type="date" className="input mt-1 w-full" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              End (NY date)
              <input type="date" className="input mt-1 w-full" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            </label>
            <label className="block text-[11px] text-muted">
              Balance
              <input type="number" className="input mt-1 w-full" value={balance} onChange={(e) => setBalance(Number(e.target.value))} />
            </label>
            <label className="block text-[11px] text-muted">
              Commission
              <input
                type="number"
                step="0.1"
                placeholder="auto"
                className="input mt-1 w-full"
                value={commission}
                onChange={(e) => setCommission(e.target.value === '' ? '' : Number(e.target.value))}
              />
            </label>
            <label className="block text-[11px] text-muted">
              Slippage (ticks)
              <input
                type="number"
                step="0.1"
                placeholder="auto"
                className="input mt-1 w-full"
                value={slippage}
                onChange={(e) => setSlippage(e.target.value === '' ? '' : Number(e.target.value))}
              />
            </label>
          </div>

          {descriptor && Object.keys(descriptor.params).length > 0 && (
            <details open className="rounded border border-line p-2">
              <summary className="cursor-pointer text-[11px] uppercase tracking-wider text-muted">
                Strategy parameters
              </summary>
              <div className="mt-2 space-y-1">
                {Object.entries(descriptor.params).map(([name, spec]) => {
                  const value = params[name] ?? spec.default;
                  if (spec.type === 'bool') {
                    return (
                      <label key={name} className="flex items-center justify-between text-[11px]">
                        <span className="text-muted">{spec.label}</span>
                        <input
                          type="checkbox"
                          checked={Boolean(value)}
                          onChange={(e) => setParams((p) => ({ ...p, [name]: e.target.checked }))}
                          className="h-3.5 w-3.5 accent-emerald-400"
                        />
                      </label>
                    );
                  }
                  if (spec.type === 'multiselect') {
                    const cur = Array.isArray(value) ? (value as string[]) : [];
                    return (
                      <div key={name} className="text-[11px]">
                        <div className="text-muted">{spec.label}</div>
                        <div className="mt-1 flex flex-wrap gap-1">
                          {(spec.options || []).map((raw) => {
                            // options may be plain values or [value, label] pairs
                            const [v, l] = Array.isArray(raw) ? raw : [raw, raw];
                            return (
                            <button
                              key={v}
                              className={`rounded border px-1.5 py-0.5 text-[10px] ${
                                cur.includes(v) ? 'border-accent/60 bg-accent/10 text-accent' : 'border-line text-muted'
                              }`}
                              onClick={() =>
                                setParams((p) => ({
                                  ...p,
                                  [name]: cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v],
                                }))
                              }
                            >
                              {l}
                            </button>
                            );
                          })}
                        </div>
                      </div>
                    );
                  }
                  if (spec.type === 'select') {
                    return (
                      <label key={name} className="flex items-center justify-between text-[11px]">
                        <span className="text-muted">{spec.label}</span>
                        <select
                          className="input max-w-[140px]"
                          value={String(value)}
                          onChange={(e) => setParams((p) => ({ ...p, [name]: e.target.value }))}
                        >
                          {(spec.options || []).map(([v, l]) => (
                            <option key={v} value={v}>
                              {l}
                            </option>
                          ))}
                        </select>
                      </label>
                    );
                  }
                  if (spec.type === 'time') {
                    return (
                      <label key={name} className="flex items-center justify-between text-[11px]">
                        <span className="text-muted">{spec.label}</span>
                        <input
                          type="time"
                          className="input w-[92px]"
                          value={String(value)}
                          onChange={(e) => setParams((p) => ({ ...p, [name]: e.target.value }))}
                        />
                      </label>
                    );
                  }
                  return (
                    <label key={name} className="flex items-center justify-between text-[11px]">
                      <span className="text-muted">{spec.label}</span>
                      <input
                        type="number"
                        step={spec.step ?? 1}
                        className="input w-[92px]"
                        value={Number(value)}
                        onChange={(e) => setParams((p) => ({ ...p, [name]: Number(e.target.value) }))}
                      />
                    </label>
                  );
                })}
              </div>
            </details>
          )}

          <button className="btn-primary w-full" onClick={run} disabled={Boolean(running)}>
            {running ? 'Running…' : 'Run backtest'}
          </button>
          {error && <div className="text-[11px] text-bear">{error}</div>}
          {jobs.length > 0 && (
            <div className="space-y-1 pt-1">
              {jobs.map((j) => (
                <div key={j.id} className="text-[10px] text-muted">
                  {j.id} · {j.status} · {Math.round(j.progress)}%
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="panel overflow-hidden">
        <div className="panel-title">
          <span>Saved backtests</span>
          <span className="chip">{list.length}</span>
        </div>
        <table className="w-full text-[12px]">
          <thead className="border-b border-line text-left text-[10px] uppercase tracking-wider text-muted">
            <tr>
              <th className="px-3 py-2">Created</th>
              <th className="px-3 py-2">Strategy</th>
              <th className="px-3 py-2">Instrument</th>
              <th className="px-3 py-2">Period</th>
              <th className="px-3 py-2 text-right">Trades</th>
              <th className="px-3 py-2 text-right">Win %</th>
              <th className="px-3 py-2 text-right">Net</th>
              <th className="px-3 py-2 text-right">PF</th>
              <th className="px-3 py-2 text-right">Max DD</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.map((b) => (
              <tr key={b.id} className="border-b border-line/50 hover:bg-panel2/50">
                <td className="px-3 py-1.5 font-mono text-[10px] text-muted">
                  {fmtDateTime(b.createdAt)} · {b.id}
                </td>
                <td className="px-3 py-1.5">
                  <div>{b.strategyId}</div>
                  <div className="text-[10px] text-muted">{paramsLabel(b)}</div>
                </td>
                <td className="px-3 py-1.5 font-mono">{b.instrument} {b.timeframe}</td>
                <td className="px-3 py-1.5 font-mono text-[10px] text-muted">
                  {b.start ? new Date(b.start * 1000).toISOString().slice(0, 10) : '—'} →{' '}
                  {b.end ? new Date(b.end * 1000).toISOString().slice(0, 10) : '—'}
                </td>
                <td className="px-3 py-1.5 text-right font-mono">{b.trades}</td>
                <td className="px-3 py-1.5 text-right font-mono">{fmtPct(b.winRate)}</td>
                <td className={`px-3 py-1.5 text-right font-mono ${(b.netProfit ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                  {fmtMoney(b.netProfit)}
                </td>
                <td className="px-3 py-1.5 text-right font-mono">{b.profitFactor?.toFixed(2) ?? '—'}</td>
                <td className="px-3 py-1.5 text-right font-mono text-muted">{fmtMoney(b.maxDrawdown)}</td>
                <td className="px-3 py-1.5 text-right whitespace-nowrap">
                  <button
                    className="btn mr-1 px-2 py-0.5 text-[10px]"
                    onClick={() => copyLink(b.id)}
                    title="Copier le lien de ce backtest"
                  >
                    {copied === b.id ? '✓ copié' : '🔗'}
                  </button>
                  <button className="btn mr-1" onClick={() => setInfoId(b.id)} title="Backtest details">
                    ⓘ
                  </button>
                  <Link href={`/trades?backtest=${b.id}`} className="btn mr-1">
                    Trades
                  </Link>
                  <Link href={`/backtests/${b.id}`} className="btn">
                    Open
                  </Link>
                </td>
              </tr>
            ))}
            {list.length === 0 && (
              <tr>
                <td colSpan={10} className="px-3 py-6 text-center text-muted">
                  No backtest yet — run one on the left.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {infoId && <BacktestInfoModal backtestId={infoId} onClose={() => setInfoId(null)} />}
    </div>
  );
}

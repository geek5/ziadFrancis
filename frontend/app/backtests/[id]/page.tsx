'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import BacktestInfoModal from '@/components/backtests/BacktestInfoModal';
import { EquityChart, MonthlyTable, RDistribution, StatGrid } from '@/components/dashboard/StatCard';
import TradeExplorer from '@/components/trades/TradeExplorer';
import { api } from '@/lib/api';
import { fmtDateTime, fmtMoney } from '@/lib/time';
import type { EquityPoint, Statistics } from '@/types';

interface BacktestDetail {
  id: string;
  createdAt?: number;
  strategyId?: string;
  instrument?: string;
  timeframe?: string;
  start?: number | null;
  end?: number | null;
  statistics: Statistics;
  config?: {
    instrument?: string;
    timeframe?: string;
    start?: number | null;
    end?: number | null;
    strategyId?: string;
    strategyParams?: Record<string, unknown>;
    execution?: Record<string, unknown>;
  };
}

export default function BacktestDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params?.id as string;
  const [detail, setDetail] = useState<BacktestDetail | null>(null);
  const [equity, setEquity] = useState<EquityPoint[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showInfo, setShowInfo] = useState(false);

  useEffect(() => {
    if (!id) return;
    (async () => {
      try {
        const r = await api.get<BacktestDetail & { backtest?: BacktestDetail }>(`/api/backtests/${id}`);
        const data = r.backtest ?? r;
        setDetail({
          ...data,
          statistics: data.statistics ?? (r as unknown as { statistics: Statistics }).statistics,
        });
        const eq = await api.get<{ equity: EquityPoint[] }>(`/api/backtests/${id}/equity`);
        setEquity(eq.equity || []);
      } catch (e) {
        setError(String(e));
      }
    })();
  }, [id]);

  const stats = detail?.statistics;
  const drawdown = useMemo(
    () => (stats?.drawdownCurve || []).map((d) => ({ time: d.time, drawdown: d.drawdown })),
    [stats],
  );

  if (error) {
    return <div className="rounded border border-bear/40 bg-bear/10 px-3 py-2 text-bear">{error}</div>;
  }
  if (!stats) {
    return <div className="p-6 text-muted">Loading backtest…</div>;
  }

  const cfg = detail?.config ?? {};
  const instrument = cfg.instrument ?? detail?.instrument ?? 'MNQ';
  const timeframe = cfg.timeframe ?? detail?.timeframe ?? '15s';

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/backtests" className="btn">
          ← Backtests
        </Link>
        <h1 className="font-mono text-[14px] text-slate-100">{cfg.strategyId ?? detail?.strategyId}</h1>
        <span className="chip">{instrument} · {timeframe}</span>
        <span className="chip">
          {cfg.start ? fmtDateTime(cfg.start) : '—'} → {cfg.end ? fmtDateTime(cfg.end) : '—'}
        </span>
        <button className="chip hover:border-accent/50" onClick={() => setShowInfo(true)} title="Backtest details">
          {detail?.id} ⓘ
        </button>
        <span className={`ml-auto font-mono ${stats.netProfit >= 0 ? 'text-bull' : 'text-bear'}`}>
          {fmtMoney(stats.netProfit)} ({stats.returnPct >= 0 ? '+' : ''}
          {(stats.returnPct * 100).toFixed(2)}%)
        </span>
      </div>

      <StatGrid stats={stats} />

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[2fr_1fr]">
        <div className="panel">
          <div className="panel-title">
            <span>Equity curve & drawdown</span>
            <span className="chip">{equity.length} points</span>
          </div>
          <EquityChart equity={equity} drawdown={drawdown} height={280} />
        </div>
        <div className="panel">
          <div className="panel-title">
            <span>R-multiple distribution</span>
          </div>
          <RDistribution dist={stats.rDistribution} />
          <div className="grid grid-cols-2 gap-2 px-3 pb-3 text-[11px]">
            <div className="rounded border border-line p-2">
              <div className="text-muted">Long</div>
              <div className="font-mono">
                {stats.byDirection.long.trades} · {fmtMoney(stats.byDirection.long.net)}
              </div>
            </div>
            <div className="rounded border border-line p-2">
              <div className="text-muted">Short</div>
              <div className="font-mono">
                {stats.byDirection.short.trades} · {fmtMoney(stats.byDirection.short.net)}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
        <div className="panel">
          <div className="panel-title">Monthly performance</div>
          <div className="max-h-[260px] overflow-y-auto">
            <MonthlyTable monthly={stats.monthly} />
          </div>
        </div>
        <div className="panel">
          <div className="panel-title">By session</div>
          <table className="w-full text-[11px]">
            <tbody>
              {Object.entries(stats.bySession).map(([k, v]) => (
                <tr key={k} className="border-b border-line/40">
                  <td className="px-3 py-1 font-mono">{k}</td>
                  <td className="px-3 py-1 text-right font-mono">{v.trades}</td>
                  <td className="px-3 py-1 text-right font-mono">{Math.round(v.winRate * 100)}%</td>
                  <td className={`px-3 py-1 text-right font-mono ${v.dollars >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {fmtMoney(v.dollars)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="panel">
          <div className="panel-title">By exit reason</div>
          <table className="w-full text-[11px]">
            <tbody>
              {Object.entries(stats.byExitReason).map(([k, v]) => (
                <tr key={k} className="border-b border-line/40">
                  <td className="px-3 py-1 font-mono">{k}</td>
                  <td className="px-3 py-1 text-right font-mono">{v.trades}</td>
                  <td className={`px-3 py-1 text-right font-mono ${v.dollars >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {fmtMoney(v.dollars)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <TradeExplorer backtestId={detail?.id ?? id} instrument={instrument} timeframe={timeframe} />

      {showInfo && <BacktestInfoModal backtestId={detail?.id ?? id} onClose={() => setShowInfo(false)} />}
    </div>
  );
}

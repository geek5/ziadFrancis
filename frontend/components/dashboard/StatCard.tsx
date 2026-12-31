'use client';

import { useEffect, useMemo, useRef, type ReactNode } from 'react';
import {
  AreaSeries,
  ColorType,
  LineSeries,
  createChart,
  type UTCTimestamp,
} from 'lightweight-charts';
import type { EquityPoint, Statistics } from '@/types';
import { fmtMoney, fmtNumber, fmtPct } from '@/lib/time';

export function StatCard({
  label,
  value,
  tone = 'neutral',
  hint,
}: {
  label: string;
  value: string;
  tone?: 'neutral' | 'pos' | 'neg';
  hint?: ReactNode;
}) {
  const color = tone === 'pos' ? 'text-bull' : tone === 'neg' ? 'text-bear' : 'text-ink';
  return (
    <div className="rounded-lg border border-line bg-panel2/60 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wider text-muted">{label}</div>
      <div className={`mt-0.5 font-mono text-[15px] ${color}`}>{value}</div>
      {hint && <div className="text-[10px] text-muted">{hint}</div>}
    </div>
  );
}

export function StatGrid({ stats }: { stats: Statistics }) {
  const net = stats.netProfit;
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
      <StatCard label="Net Profit" value={fmtMoney(net)} tone={net >= 0 ? 'pos' : 'neg'}
        hint={`gross ${fmtMoney(stats.grossNetProfit)} · costs ${fmtMoney(stats.totalCommission)}`} />
      <StatCard label="Gross Profit" value={fmtMoney(stats.grossProfit)} tone="pos" />
      <StatCard label="Gross Loss" value={fmtMoney(stats.grossLoss)} tone="neg" />
      <StatCard label="Win Rate" value={fmtPct(stats.winRate)}
        hint={<><span className="badge badge-win">{stats.wins}W</span> <span className="badge badge-loss">{stats.losses}L</span></>} />
      <StatCard label="Profit Factor" value={stats.profitFactor === null ? '∞' : fmtNumber(stats.profitFactor)} />
      <StatCard label="Expectancy" value={fmtMoney(stats.expectancy)} tone={stats.expectancy >= 0 ? 'pos' : 'neg'} />
      <StatCard label="Avg Win" value={fmtMoney(stats.avgWin)} tone="pos" />
      <StatCard label="Avg Loss" value={fmtMoney(-stats.avgLoss)} tone="neg" />
      <StatCard label="Max Drawdown" value={fmtMoney(stats.maxDrawdown)} tone="neg"
        hint={`${fmtPct(stats.maxDrawdownPct)} of peak`} />
      <StatCard label="Trades" value={String(stats.trades)} hint={`${stats.tradingDays} days`} />
      <StatCard label="Positive days" value={String(stats.daysPositive)} tone="pos"
        hint={`${stats.daysNegative} negative`} />
      <StatCard label="Sharpe" value={stats.sharpe === null ? '—' : fmtNumber(stats.sharpe)}
        hint={stats.sharpe === null ? 'needs ≥ 20 days' : 'daily, annualised'} />
    </div>
  );
}

export function EquityChart({ equity, drawdown, height = 240 }: {
  equity: EquityPoint[];
  drawdown: { time: number; drawdown: number }[];
  height?: number;
}) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#64748b', fontSize: 10 },
      grid: { vertLines: { color: '#eef2f7' }, horzLines: { color: '#eef2f7' } },
      rightPriceScale: { borderColor: '#e2e8f0' },
      timeScale: { borderColor: '#e2e8f0', timeVisible: true },
      autoSize: true,
    });
    const area = chart.addSeries(AreaSeries, {
      lineColor: '#059669',
      topColor: 'rgba(61,220,151,0.25)',
      bottomColor: 'rgba(61,220,151,0.02)',
      lineWidth: 2,
      priceLineVisible: false,
    });
    const dd = chart.addSeries(LineSeries, { color: '#f23645', lineWidth: 1, priceLineVisible: false }, 1);
    chart.panes()[1]?.setHeight(70);

    const eqData = equity.map((p) => ({ time: p.time as UTCTimestamp, value: p.equity }));
    area.setData(eqData);
    dd.setData(drawdown.map((p) => ({ time: p.time as UTCTimestamp, value: -p.drawdown })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [equity, drawdown]);

  return <div ref={ref} style={{ height }} className="w-full" />;
}

export function RDistribution({ dist }: { dist: Record<string, number> }) {
  const entries = useMemo(
    () => Object.entries(dist).sort((a, b) => Number(a[0]) - Number(b[0])),
    [dist],
  );
  const max = Math.max(1, ...entries.map(([, v]) => v));
  if (!entries.length) return <div className="p-3 text-[11px] text-muted">No trades</div>;
  return (
    <div className="flex h-[120px] items-end gap-[2px] px-3 pb-2">
      {entries.map(([k, v]) => (
        <div key={k} className="flex flex-1 flex-col items-center justify-end gap-1">
          <div
            className={`w-full rounded-t ${Number(k) >= 0 ? 'bg-bull/70' : 'bg-bear/70'}`}
            style={{ height: `${(v / max) * 88}px` }}
            title={`${k}R · ${v} trades`}
          />
          <span className="font-mono text-[8px] text-muted">{k}</span>
        </div>
      ))}
    </div>
  );
}

export function MonthlyTable({ monthly }: { monthly: Statistics['monthly'] }) {
  const rows = Object.entries(monthly).sort((a, b) => a[0].localeCompare(b[0]));
  const max = Math.max(1, ...rows.map(([, v]) => Math.abs(v.dollars)));
  return (
    <table className="w-full text-[11px]">
      <thead className="text-left text-[10px] uppercase text-muted">
        <tr>
          <th className="px-3 py-1">Month</th>
          <th className="px-3 py-1 text-right">Trades</th>
          <th className="px-3 py-1 text-right">Win %</th>
          <th className="px-3 py-1 text-right">Net</th>
          <th className="px-3 py-1"> </th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([m, v]) => (
          <tr key={m} className="border-t border-line/40">
            <td className="px-3 py-1 font-mono">{m}</td>
            <td className="px-3 py-1 text-right font-mono">{v.trades}</td>
            <td className="px-3 py-1 text-right font-mono">
              {v.trades ? fmtPct(v.wins / v.trades, 0) : '—'}
            </td>
            <td className={`px-3 py-1 text-right font-mono ${v.dollars >= 0 ? 'text-bull' : 'text-bear'}`}>
              {fmtMoney(v.dollars)}
            </td>
            <td className="px-3 py-1">
              <div
                className={`h-1.5 rounded ${v.dollars >= 0 ? 'bg-bull/60' : 'bg-bear/60'}`}
                style={{ width: `${(Math.abs(v.dollars) / max) * 100}%` }}
              />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

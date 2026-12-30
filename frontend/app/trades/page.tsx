'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import TradeExplorer from '@/components/trades/TradeExplorer';
import { api } from '@/lib/api';
import { fmtDateTime, fmtMoney, fmtPct } from '@/lib/time';
import type { BacktestSummary } from '@/types';

export default function TradesPage() {
  const [backtests, setBacktests] = useState<BacktestSummary[]>([]);
  const [selected, setSelected] = useState<string>('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get('backtest');
    (async () => {
      try {
        const r = await api.get<{ backtests: BacktestSummary[] }>('/api/backtests');
        setBacktests(r.backtests);
        const hit = wanted && r.backtests.find((b) => b.id === wanted);
        if (r.backtests.length && !selected) setSelected(hit ? wanted : r.backtests[0].id);
      } catch (e) {
        setError(String(e));
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const current = backtests.find((b) => b.id === selected);

  return (
    <div className="space-y-4">
      <div className="panel">
        <div className="panel-title">
          <span>Select a backtest</span>
          <span className="chip">{backtests.length} available</span>
        </div>
        <div className="flex flex-wrap gap-2 p-3">
          {backtests.map((b) => (
            <button
              key={b.id}
              onClick={() => setSelected(b.id)}
              className={`rounded border px-3 py-1.5 text-left text-[11px] transition ${
                b.id === selected
                  ? 'border-accent/60 bg-accent/10'
                  : 'border-line bg-panel2/40 hover:border-accent/30'
              }`}
            >
              <div className="font-mono text-muted">{fmtDateTime(b.createdAt)}</div>
              <div>
                {b.strategyId} · {b.instrument} {b.timeframe}
              </div>
              <div className={`font-mono ${(b.netProfit ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                {fmtMoney(b.netProfit)} · {b.trades} trades · {fmtPct(b.winRate)}
              </div>
            </button>
          ))}
          {!backtests.length && (
            <div className="text-[12px] text-muted">
              No backtest yet —{' '}
              <Link href="/backtests" className="text-accent underline">
                run one first
              </Link>
              .
            </div>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded border border-bear/40 bg-bear/10 px-3 py-2 text-[12px] text-bear">
          {error}
        </div>
      )}

      {selected && current && (
        <TradeExplorer
          key={selected}
          backtestId={selected}
          instrument={current.instrument}
          timeframe={current.timeframe}
        />
      )}
    </div>
  );
}

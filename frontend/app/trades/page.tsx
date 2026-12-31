'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useState } from 'react';
import TradeExplorer from '@/components/trades/TradeExplorer';
import { api } from '@/lib/api';
import { fmtDateTime, fmtMoney, fmtPct } from '@/lib/time';
import type { BacktestSummary } from '@/types';

/** short "k=v" summary of the strategy parameters (RR, swing length, …) */
function paramsLabel(b: BacktestSummary): string {
  const p = b.strategyParams || {};
  const parts = Object.entries(p)
    .filter(([, v]) => v !== null && v !== undefined && v !== '' && !Array.isArray(v))
    .map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`);
  return parts.length ? parts.join(' · ') : 'default params';
}

function clockTime(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString('fr-FR', { hour12: false });
}

export default function TradesPage() {
  const [backtests, setBacktests] = useState<BacktestSummary[]>([]);
  const [selected, setSelected] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const select = useCallback((id: string) => {
    setSelected(id);
    // the URL always carries the backtest: the page can be shared as a link
    const url = new URL(window.location.href);
    url.searchParams.set('backtest', id);
    window.history.replaceState(null, '', url.toString());
  }, []);

  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get('backtest');
    (async () => {
      try {
        const r = await api.get<{ backtests: BacktestSummary[] }>('/api/backtests');
        setBacktests(r.backtests);
        const hit = wanted && r.backtests.find((b) => b.id === wanted);
        if (r.backtests.length && !selected) select(hit ? wanted : r.backtests[0].id);
      } catch (e) {
        setError(String(e));
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const current = useMemo(
    () => backtests.find((b) => b.id === selected),
    [backtests, selected],
  );

  const copyLink = (id: string) => {
    const url = `${window.location.origin}/trades?backtest=${id}`;
    navigator.clipboard?.writeText(url).then(
      () => {
        setCopied(id);
        window.setTimeout(() => setCopied((c) => (c === id ? null : c)), 1500);
      },
      () => undefined,
    );
  };

  return (
    <div className="space-y-4">
      <div className="panel overflow-hidden">
        <div className="panel-title">
          <span>Backtests</span>
          <span className="chip">{backtests.length} available</span>
        </div>
        <table className="w-full text-[12px]">
          <thead className="border-b border-line text-left text-[10px] uppercase tracking-wider text-muted">
            <tr>
              <th className="px-3 py-2">Run</th>
              <th className="px-3 py-2">Strategy</th>
              <th className="px-3 py-2">TF</th>
              <th className="px-3 py-2 text-right">Trades</th>
              <th className="px-3 py-2 text-right">Win %</th>
              <th className="px-3 py-2 text-right">Net</th>
              <th className="px-3 py-2 text-right">PF</th>
              <th className="px-3 py-2 text-right">Link</th>
            </tr>
          </thead>
          <tbody>
            {backtests.map((b) => {
              const active = b.id === selected;
              return (
                <tr
                  key={b.id}
                  onClick={() => select(b.id)}
                  className={`cursor-pointer border-b border-line/50 transition ${
                    active ? 'bg-accent/10' : 'hover:bg-panel2/50'
                  }`}
                >
                  <td className="px-3 py-1.5 font-mono text-[10px]">
                    <div className="text-muted">{fmtDateTime(b.createdAt)}</div>
                    <div className="text-[10px] opacity-70">
                      {clockTime(b.createdAt)} · {b.id}
                    </div>
                  </td>
                  <td className="px-3 py-1.5">
                    <div>{b.strategyId}</div>
                    <div className="text-[10px] text-muted">{paramsLabel(b)}</div>
                  </td>
                  <td className="px-3 py-1.5 font-mono">{b.timeframe}</td>
                  <td className="px-3 py-1.5 text-right font-mono">{b.trades ?? '—'}</td>
                  <td className="px-3 py-1.5 text-right font-mono">{fmtPct(b.winRate)}</td>
                  <td
                    className={`px-3 py-1.5 text-right font-mono ${
                      (b.netProfit ?? 0) >= 0 ? 'text-bull' : 'text-bear'
                    }`}
                  >
                    {fmtMoney(b.netProfit)}
                  </td>
                  <td className="px-3 py-1.5 text-right font-mono">
                    {b.profitFactor?.toFixed(2) ?? '—'}
                  </td>
                  <td className="px-3 py-1.5 text-right whitespace-nowrap">
                    <button
                      className="btn mr-1 px-2 py-0.5 text-[10px]"
                      title="Copier le lien de ce backtest"
                      onClick={(e) => {
                        e.stopPropagation();
                        copyLink(b.id);
                        select(b.id);
                      }}
                    >
                      {copied === b.id ? '✓ copié' : '🔗'}
                    </button>
                    <Link
                      href={`/trades?backtest=${b.id}`}
                      className="btn px-2 py-0.5 text-[10px]"
                      onClick={(e) => e.stopPropagation()}
                      title="Ouvrir ce backtest dans la barre d'adresse"
                    >
                      Open
                    </Link>
                  </td>
                </tr>
              );
            })}
            {!backtests.length && (
              <tr>
                <td colSpan={8} className="px-3 py-6 text-center text-muted">
                  No backtest yet —{' '}
                  <Link href="/backtests" className="text-accent underline">
                    run one first
                  </Link>
                  .
                </td>
              </tr>
            )}
          </tbody>
        </table>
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

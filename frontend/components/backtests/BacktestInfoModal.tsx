'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import Modal from '@/components/ui/Modal';
import { api } from '@/lib/api';
import { fmtDateTime, fmtMoney, fmtPct } from '@/lib/time';

interface BacktestInfo {
  id: string;
  createdAt?: number;
  strategyId?: string;
  instrument?: string;
  timeframe?: string;
  start?: number | null;
  end?: number | null;
  path?: string;
  meta?: Record<string, unknown>;
  config?: {
    instrument?: string;
    timeframe?: string;
    start?: number | null;
    end?: number | null;
    strategyId?: string;
    strategyParams?: Record<string, unknown>;
    indicatorParams?: Record<string, unknown>;
    execution?: Record<string, unknown>;
    warmupBars?: number;
    instruments?: string[] | null;
  };
  statistics?: Record<string, unknown>;
}

interface ResultFile {
  bars?: number;
  durationSeconds?: number;
  cancelled?: boolean;
  startedAt?: number;
  finishedAt?: number;
  dataFingerprint?: string;
  indicatorVersions?: Record<string, string>;
  strategyVersion?: string;
  perInstrument?: Record<string, unknown>;
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <tr className="border-b border-line/40">
      <td className="w-[46%] px-2 py-1 text-muted">{k}</td>
      <td className="px-2 py-1 font-mono break-all text-slate-100">{v}</td>
    </tr>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="panel overflow-hidden">
      <div className="panel-title text-[10px]">{title}</div>
      <div className="p-1">{children}</div>
    </div>
  );
}

function fmtValue(v: unknown): React.ReactNode {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') return String(Math.round(v * 1e6) / 1e6);
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/** Everything the platform knows about one saved backtest. */
export default function BacktestInfoModal({
  backtestId,
  onClose,
}: {
  backtestId: string;
  onClose: () => void;
}) {
  const [info, setInfo] = useState<BacktestInfo | null>(null);
  const [file, setFile] = useState<ResultFile | null>(null);
  const [trades, setTrades] = useState<{ total: number; firstUid?: string; lastUid?: string } | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const r = await api.get<{ backtest?: BacktestInfo } & BacktestInfo>(`/api/backtests/${backtestId}`);
        const b = r.backtest ?? r;
        setInfo(b);
        const [res, t] = await Promise.all([
          api.get<{ backtest?: { path?: string } }>(`/api/backtests/${backtestId}`),
          api.get<{ trades: { uid?: string }[]; total: number }>(
            `/api/backtests/${backtestId}/trades?limit=1`,
          ),
        ]);
        setTrades({
          total: t.total,
          firstUid: t.trades?.[0]?.uid,
          lastUid: t.trades?.length ? `${backtestId}-${String(t.total).padStart(4, '0')}` : undefined,
        });
        void res;
        // result.json holds runtime facts that are not in the sqlite row
        try {
          const raw = await fetch(`/api/backtests/${backtestId}/result-file`).then((x) =>
            x.ok ? x.json() : null,
          );
          if (raw) setFile(raw as ResultFile);
        } catch {
          /* optional */
        }
      } catch (e) {
        setError(String(e));
      }
    })();
  }, [backtestId]);

  const cfg = info?.config ?? {};
  const exec = (cfg.execution ?? {}) as Record<string, unknown>;
  const strategyParams = cfg.strategyParams ?? {};
  const indicatorParams = cfg.indicatorParams ?? {};
  const stats = (info?.statistics ?? {}) as Record<string, unknown>;

  return (
    <Modal
      title={`Backtest ${backtestId}`}
      subtitle={info ? `${fmtDateTime(info.createdAt ?? 0)} · ${cfg.strategyId ?? info.strategyId ?? ''}` : 'loading…'}
      onClose={onClose}
      width={860}
      footer={
        <>
          <Link href={`/backtests/${backtestId}`} className="btn-primary">
            Open backtest
          </Link>
          <Link href={`/trades?backtest=${backtestId}`} className="btn">
            Trades
          </Link>
          <span className="ml-auto text-[10px] text-muted">Esc to close</span>
        </>
      }
    >
      {error && <div className="text-bear">{error}</div>}
      {!info && !error && <div className="text-muted">Loading backtest…</div>}

      {info && (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          <Block title="Identity">
            <table className="w-full text-[11px]">
              <tbody>
                <Row k="Backtest ID" v={info.id} />
                <Row k="Created" v={fmtDateTime(info.createdAt ?? 0)} />
                <Row k="Strategy" v={`${cfg.strategyId ?? info.strategyId ?? '—'}`} />
                <Row
                  k="Strategy version"
                  v={String(file?.strategyVersion ?? info.meta?.strategyVersion ?? '—')}
                />
                <Row k="Instrument" v={`${cfg.instrument ?? info.instrument} · ${cfg.timeframe ?? info.timeframe}`} />
                <Row k="Period" v={`${cfg.start ? fmtDateTime(cfg.start) : '—'} → ${cfg.end ? fmtDateTime(cfg.end) : '—'}`} />
                <Row k="Bars processed" v={String(file?.bars ?? info.meta?.bars ?? '—')} />
                <Row k="Duration" v={file ? `${(file.durationSeconds ?? 0).toFixed(2)} s` : '—'} />
                <Row k="Cancelled" v={(file?.cancelled ?? info.meta?.cancelled) ? 'yes' : 'no'} />
                <Row k="Data fingerprint" v={file?.dataFingerprint ?? '—'} />
                <Row k="Warmup bars" v={cfg.warmupBars ?? 0} />
              </tbody>
            </table>
          </Block>

          <Block title="Result">
            <table className="w-full text-[11px]">
              <tbody>
                <Row k="Trades" v={String(trades?.total ?? stats.trades ?? '—')} />
                <Row k="Trade IDs" v={trades?.firstUid && trades?.lastUid ? `${trades.firstUid} → ${trades.lastUid}` : '—'} />
                <Row k="Net profit" v={fmtMoney(Number(stats.netProfit ?? 0))} />
                <Row k="Win rate" v={fmtPct(Number(stats.winRate ?? 0))} />
                <Row k="Profit factor" v={stats.profitFactor != null ? Number(stats.profitFactor).toFixed(3) : '—'} />
                <Row k="Max drawdown" v={fmtMoney(Number(stats.maxDrawdown ?? 0))} />
                <Row k="Return" v={`${(Number(stats.returnPct ?? 0) * 100).toFixed(2)} %`} />
                <Row k="Initial balance" v={fmtMoney(Number(stats.initialBalance ?? 0))} />
                <Row k="Final equity" v={fmtMoney(Number(stats.finalEquity ?? 0))} />
                <Row k="Total commission" v={fmtMoney(Number(stats.totalCommission ?? 0))} />
                <Row k="Storage path" v={info.path ?? '—'} />
              </tbody>
            </table>
          </Block>

          <Block title="Strategy parameters">
            <table className="w-full text-[11px]">
              <tbody>
                {Object.keys(strategyParams).length === 0 && <Row k="—" v="defaults" />}
                {Object.entries(strategyParams).map(([k, v]) => (
                  <Row key={k} k={k} v={fmtValue(v)} />
                ))}
              </tbody>
            </table>
          </Block>

          <Block title="Execution assumptions">
            <table className="w-full text-[11px]">
              <tbody>
                {Object.keys(exec).length === 0 && <Row k="—" v="defaults" />}
                {Object.entries(exec).map(([k, v]) => (
                  <Row key={k} k={k} v={fmtValue(v)} />
                ))}
              </tbody>
            </table>
          </Block>

          <Block title="Indicator parameters">
            <table className="w-full text-[11px]">
              <tbody>
                {Object.keys(indicatorParams).length === 0 && <Row k="—" v="strategy defaults" />}
                {Object.entries(indicatorParams).map(([k, v]) => (
                  <Row key={k} k={k} v={fmtValue(v)} />
                ))}
              </tbody>
            </table>
          </Block>

          <Block title="Indicator versions">
            <table className="w-full text-[11px]">
              <tbody>
                {Object.keys(file?.indicatorVersions ?? {}).length === 0 && <Row k="—" v="—" />}
                {Object.entries(file?.indicatorVersions ?? {}).map(([k, v]) => (
                  <Row key={k} k={k} v={v} />
                ))}
              </tbody>
            </table>
          </Block>
        </div>
      )}
    </Modal>
  );
}

'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  clicksNeeded,
  describeDrawing,
  drawingId,
  drawingsToVisuals,
  specFrom,
  TOOL_LABELS,
  TOOL_ORDER,
  type Drawing,
  type Spec,
  type ToolKind,
} from '@/lib/drawings';
import { loadJson, saveJson } from '@/lib/store';
import type { InstrumentInfo, Visual } from '@/types';

const STORAGE_PREFIX = 'sm.tradeExplorer.drawings.v1';

export interface DrawingTools {
  drawings: Drawing[];
  tool: ToolKind | null;
  pending: { time: number; price: number } | null;
  open: boolean;
  setOpen: (v: boolean) => void;
  arm: (kind: ToolKind | null) => void;
  onPointClick: (p: { time: number; price: number }) => void;
  remove: (id: string) => void;
  clear: () => void;
  visuals: Visual[];
  /** true while a tool needs a first / second click */
  hint: string | null;
}

/**
 * Drawing tools state, persisted per instrument in localStorage.
 *
 * Pass the pointer callback to <ChartCanvas onPointClick={...} /> and render
 * <DrawToolbar tools={...} spec={...} /> next to the chart.
 */
export function useDrawingTools(instrument: string, spec: Spec): DrawingTools {
  const key = `${STORAGE_PREFIX}.${instrument}`;
  const [drawings, setDrawings] = useState<Drawing[]>(() => loadJson<Drawing[]>(key, []));
  const [tool, setTool] = useState<ToolKind | null>(null);
  const [pending, setPending] = useState<{ time: number; price: number } | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    setDrawings(loadJson<Drawing[]>(key, []));
    setTool(null);
    setPending(null);
  }, [key]);

  useEffect(() => {
    saveJson(key, drawings);
  }, [key, drawings]);

  const arm = useCallback((kind: ToolKind | null) => {
    setTool(kind);
    setPending(null);
    if (kind) setOpen(true);
  }, []);

  const onPointClick = useCallback(
    (p: { time: number; price: number }) => {
      if (!tool) return;
      if (clicksNeeded(tool) === 1) {
        setDrawings((d) => [...d, { id: drawingId(tool), kind: tool, t1: p.time, p1: p.price }]);
        setTool(null);
        return;
      }
      if (!pending) {
        setPending(p);
        return;
      }
      setDrawings((d) => [
        ...d,
        {
          id: drawingId(tool),
          kind: tool,
          t1: pending.time,
          p1: pending.price,
          t2: p.time,
          p2: p.price,
        },
      ]);
      setPending(null);
      setTool(null);
    },
    [tool, pending],
  );

  // Escape cancels an armed tool
  useEffect(() => {
    if (!tool) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') arm(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [tool, arm]);

  const visuals = useMemo(() => drawingsToVisuals(drawings, spec), [drawings, spec]);

  const hint = tool
    ? `${TOOL_LABELS[tool]} — ${
        clicksNeeded(tool) === 1
          ? 'click the chart'
          : pending
            ? 'click the second point'
            : 'click the first point'
      }`
    : null;

  return {
    drawings,
    tool,
    pending,
    open,
    setOpen,
    arm,
    onPointClick,
    remove: (id: string) => setDrawings((d) => d.filter((x) => x.id !== id)),
    clear: () => setDrawings([]),
    visuals,
    hint,
  };
}

const SHORT: Record<ToolKind, string> = {
  fib: 'Fibonacci',
  trend: 'Trend line',
  rect: 'Rectangle',
  hline: 'H-line',
  vline: 'V-line',
  ruler: '📏 Measure',
};

export function DrawToolbar({ tools, spec }: { tools: DrawingTools; spec: Spec }) {
  return (
    <>
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <button
          className={`btn ${tools.open ? 'border-accent/60 text-accent' : ''}`}
          onClick={() => tools.setOpen(!tools.open)}
          title="Drawing tools"
        >
          ✎ Tools ({tools.drawings.length})
        </button>
        {tools.hint && <span className="chip border-accent/60 text-accent">{tools.hint}</span>}
        {tools.tool && (
          <button className="btn" onClick={() => tools.arm(null)}>
            Cancel (Esc)
          </button>
        )}
        <span className="ml-auto font-mono text-[10px] text-muted">
          tick {spec.tickSize} = ${spec.tickValue.toFixed(2)} · 1 pt = ${spec.pointValue.toFixed(2)}
          {spec.feePerContract ? ` · fee $${spec.feePerContract.toFixed(2)}/contract` : ''}
        </span>
      </div>

      {tools.open && (
        <div className="mb-1 rounded border border-line bg-panel2/40 p-2">
          <div className="flex flex-wrap gap-1">
            {TOOL_ORDER.map((k) => (
              <button
                key={k}
                className={`btn ${tools.tool === k ? 'border-accent/60 bg-accent/10 text-accent' : ''}`}
                onClick={() => tools.arm(tools.tool === k ? null : k)}
                title={TOOL_LABELS[k]}
              >
                {SHORT[k]}
              </button>
            ))}
            {tools.drawings.length > 0 && (
              <button className="btn ml-auto" onClick={tools.clear}>
                Clear all
              </button>
            )}
          </div>
          {tools.drawings.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-1">
              {tools.drawings.map((d) => (
                <span key={d.id} className="chip flex items-center gap-1">
                  {describeDrawing(d, spec)}
                  <button
                    className="text-muted hover:text-bear"
                    title="Delete"
                    onClick={() => tools.remove(d.id)}
                  >
                    ✕
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </>
  );
}

/** convenience: instrument spec straight from the /api/instruments payload */
export function useInstrumentSpec(instrument: string): Spec {
  const [info, setInfo] = useState<InstrumentInfo | null>(null);
  useEffect(() => {
    let dead = false;
    fetch('/api/instruments')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (dead || !d?.instruments) return;
        setInfo((d.instruments as InstrumentInfo[]).find((i) => i.symbol === instrument) ?? null);
      })
      .catch(() => undefined);
    return () => {
      dead = true;
    };
  }, [instrument]);
  return useMemo(() => specFrom(info), [info]);
}

'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  clicksNeeded,
  defaultColor,
  describeDrawing,
  drawingId,
  drawingsToVisuals,
  LINE_STYLES,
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
  /** drawing currently selected on the chart (handles shown, settings open) */
  selected: string | null;
  select: (id: string | null) => void;
  /** change the settings of a drawing (colour, width, style, label, anchors) */
  update: (id: string, patch: Partial<Drawing>) => void;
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
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    setDrawings(loadJson<Drawing[]>(key, []));
    setTool(null);
    setPending(null);
    setSelected(null);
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
      const color = defaultColor(tool);
      if (clicksNeeded(tool) === 1) {
        const id = drawingId(tool);
        setDrawings((d) => [...d, { id, kind: tool, t1: p.time, p1: p.price, color }]);
        setTool(null);
        setSelected(id);
        setOpen(false);          // let the chart breathe: handles stay visible
        return;
      }
      if (!pending) {
        setPending(p);
        return;
      }
      const id = drawingId(tool);
      setDrawings((d) => [
        ...d,
        {
          id,
          kind: tool,
          t1: pending.time,
          p1: pending.price,
          t2: p.time,
          p2: p.price,
          color,
        },
      ]);
      setPending(null);
      setTool(null);
      setSelected(id);
      setOpen(false);
    },
    [tool, pending],
  );

  // Escape cancels an armed tool / deselects the drawing, Delete removes it
  useEffect(() => {
    if (!tool && !selected) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName);
      if (typing) return;
      if (e.key === 'Escape') {
        if (tool) arm(null);
        else setSelected(null);
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && selected) {
        e.preventDefault();
        setDrawings((d) => d.filter((x) => x.id !== selected));
        setSelected(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [tool, selected, arm]);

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
    remove: (id: string) => {
      setDrawings((d) => d.filter((x) => x.id !== id));
      setSelected((s) => (s === id ? null : s));
    },
    clear: () => {
      setDrawings([]);
      setSelected(null);
    },
    visuals,
    hint,
    selected,
    select: setSelected,
    update: (id: string, patch: Partial<Drawing>) =>
      setDrawings((d) => d.map((x) => (x.id === id ? { ...x, ...patch } : x))),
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

/**
 * Drawing tools inside the chart's collapsible bar: one button next to the
 * timeframe buttons, the palette opening as a popover instead of taking a row
 * above the chart.
 */
export function ToolsHud({ tools, spec }: { tools: DrawingTools; spec: Spec }) {
  const selected = tools.drawings.find((d) => d.id === tools.selected) ?? null;
  return (
    <div className="relative">
      <button
        className={`btn px-2 py-0.5 text-[10px] ${
          tools.open || tools.tool ? 'border-accent/60 text-accent' : ''
        }`}
        onClick={() => tools.setOpen(!tools.open)}
        title="Drawing tools"
      >
        ✎ Tools ({tools.drawings.length})
      </button>
      {tools.hint && (
        <span className="chip ml-1 border-accent/60 text-accent">{tools.hint}</span>
      )}
      {tools.open && (
        <div className="absolute left-0 top-full z-30 mt-1 w-[22rem] max-w-[80vw] rounded border border-line bg-panel p-2 shadow-lg">
          <div className="flex flex-wrap gap-1">
            {TOOL_ORDER.map((k) => (
              <button
                key={k}
                className={`btn px-2 py-0.5 text-[10px] ${
                  tools.tool === k ? 'border-accent/60 bg-accent/10 text-accent' : ''
                }`}
                onClick={() => tools.arm(tools.tool === k ? null : k)}
                title={TOOL_LABELS[k]}
              >
                {SHORT[k]}
              </button>
            ))}
            {tools.tool && (
              <button className="btn px-2 py-0.5 text-[10px]" onClick={() => tools.arm(null)}>
                Cancel
              </button>
            )}
            {tools.drawings.length > 0 && (
              <button className="btn ml-auto px-2 py-0.5 text-[10px]" onClick={tools.clear}>
                Clear all
              </button>
            )}
          </div>
          {tools.drawings.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-1">
              {tools.drawings.map((d) => (
                <span
                  key={d.id}
                  className={`chip flex items-center gap-1 text-[10px] ${
                    tools.selected === d.id ? 'border-accent/60 text-accent' : ''
                  }`}
                >
                  <button
                    className="flex items-center gap-1"
                    title="Select — drag the handles on the chart to move it"
                    onClick={() => tools.select(tools.selected === d.id ? null : d.id)}
                  >
                    <span
                      className="inline-block h-2 w-2 rounded-sm"
                      style={{ background: d.color ?? '#38bdf8' }}
                    />
                    {describeDrawing(d, spec)}
                  </button>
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
          {selected && (
            <div className="mt-2 space-y-1.5 rounded border border-line bg-panel2/50 p-2">
              <div className="flex items-center gap-1">
                <span className="text-[10px] text-muted">
                  {describeDrawing(selected, spec)}
                </span>
                <button
                  className="ml-auto px-1 text-[10px] text-muted hover:text-ink"
                  title="Close the editor"
                  onClick={() => tools.select(null)}
                >
                  ✕
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-1">
                <input
                  type="color"
                  className="h-5 w-7 cursor-pointer rounded border border-line bg-transparent p-0"
                  title="Colour"
                  value={selected.color ?? '#38bdf8'}
                  onChange={(e) => tools.update(selected.id, { color: e.target.value })}
                />
                {[1, 2, 3].map((w) => (
                  <button
                    key={w}
                    className={`btn px-1.5 py-0.5 text-[10px] ${
                      (selected.width ?? 1) === w ? 'border-accent/60 text-accent' : ''
                    }`}
                    title={`Line width ${w}px`}
                    onClick={() => tools.update(selected.id, { width: w })}
                  >
                    {w}px
                  </button>
                ))}
                {LINE_STYLES.map((s) => (
                  <button
                    key={s.value}
                    className={`btn px-1.5 py-0.5 font-mono text-[10px] ${
                      (selected.style ?? 0) === s.value ? 'border-accent/60 text-accent' : ''
                    }`}
                    title="Line style"
                    onClick={() => tools.update(selected.id, { style: s.value })}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1">
                <input
                  className="input h-6 w-full px-1 py-0 text-[11px]"
                  placeholder="Label (defaut: le prix)"
                  value={selected.label ?? ''}
                  onChange={(e) => tools.update(selected.id, { label: e.target.value })}
                />
                <button
                  className="btn h-6 px-2 py-0 text-[10px] text-bear"
                  title="Delete (Suppr)"
                  onClick={() => tools.remove(selected.id)}
                >
                  Delete
                </button>
              </div>
              <div className="text-[10px] text-muted">
                Drag the handles on the chart to move a point, the middle square to move
                everything.
              </div>
            </div>
          )}
          <div className="mt-2 border-t border-line pt-1 font-mono text-[10px] text-muted">
            tick {spec.tickSize} = ${spec.tickValue.toFixed(2)} · 1 pt = $
            {spec.pointValue.toFixed(2)}
            {spec.feePerContract ? ` · fee $${spec.feePerContract.toFixed(2)}/contract` : ''}
          </div>
        </div>
      )}
    </div>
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

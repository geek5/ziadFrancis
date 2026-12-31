'use client';

/**
 * Chart display options shared by the Viewer, the Trade Explorer and the Replay.
 *
 * They are UI-only settings (volume pane, grid, wicks, last price line) kept in
 * localStorage so the choice survives trades, backtests and reloads.  The data
 * itself never depends on them: Python stays the single source of truth.
 */
import { useCallback, useEffect, useState } from 'react';
import { loadJson, saveJson } from '@/lib/store';

export interface ChartOptions {
  /** volume histogram pane (off by default) */
  volume: boolean;
  grid: boolean;
  /** last price line + label on the price axis */
  lastPrice: boolean;
  /** candle wicks (off = body only) */
  wicks: boolean;
}

export const DEFAULT_CHART_OPTIONS: ChartOptions = {
  volume: false,
  grid: true,
  lastPrice: true,
  wicks: true,
};

const KEY = 'sm.chart.options.v1';

export function useChartOptions(): {
  options: ChartOptions;
  setOption: <K extends keyof ChartOptions>(key: K, value: ChartOptions[K]) => void;
  reset: () => void;
} {
  const [options, setOptions] = useState<ChartOptions>(() => ({
    ...DEFAULT_CHART_OPTIONS,
    ...loadJson<Partial<ChartOptions>>(KEY, {}),
  }));

  useEffect(() => {
    saveJson(KEY, options);
  }, [options]);

  const setOption = useCallback(
    <K extends keyof ChartOptions>(key: K, value: ChartOptions[K]) => {
      setOptions((o) => ({ ...o, [key]: value }));
    },
    [],
  );
  const reset = useCallback(() => setOptions({ ...DEFAULT_CHART_OPTIONS }), []);

  return { options, setOption, reset };
}

const LABELS: Record<keyof ChartOptions, string> = {
  volume: 'Volume pane',
  grid: 'Grid',
  lastPrice: 'Last price line',
  wicks: 'Candle wicks',
};

/** Compact "⚙ Chart" button that opens the display options panel. */
export function ChartOptionsBar({
  options,
  onChange,
  onReset,
}: {
  options: ChartOptions;
  onChange: <K extends keyof ChartOptions>(key: K, value: ChartOptions[K]) => void;
  onReset: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button
        className={`btn ${open ? 'border-accent/60 text-accent' : ''}`}
        onClick={() => setOpen((v) => !v)}
        title="Chart display options"
      >
        ⚙ Chart
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-1 w-48 rounded border border-line bg-panel p-2 shadow-lg">
          {(Object.keys(LABELS) as (keyof ChartOptions)[]).map((k) => (
            <label
              key={k}
              className="flex items-center justify-between gap-2 py-0.5 text-[11px]"
            >
              <span className="text-muted">{LABELS[k]}</span>
              <input
                type="checkbox"
                checked={options[k]}
                onChange={(e) => onChange(k, e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
            </label>
          ))}
          <button className="btn mt-1 w-full justify-center" onClick={onReset}>
            Reset
          </button>
        </div>
      )}
    </div>
  );
}

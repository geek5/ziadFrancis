'use client';

/**
 * Chart timeframes: the standard ones plus the ones the user created.
 *
 * The custom names live in localStorage; creation is validated against the
 * finest stored data because Python only aggregates multiples of it.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { loadJson, saveJson } from '@/lib/store';
import { parseTimeframe, tfSeconds } from '@/lib/timeframes';

const KEY = 'sm.chart.timeframes.v1';

export function useChartTimeframes(defaults: string[], baseSeconds: number) {
  const [custom, setCustom] = useState<string[]>(() => loadJson<string[]>(KEY, []));

  useEffect(() => {
    saveJson(KEY, custom);
  }, [custom]);

  const list = useMemo(
    () => Array.from(new Set([...defaults, ...custom])).sort((a, b) => tfSeconds(a) - tfSeconds(b)),
    [defaults, custom],
  );

  const add = useCallback(
    (raw: string) => {
      const res = parseTimeframe(raw, baseSeconds);
      if (!res.tf) return res;
      setCustom((c) => (c.includes(res.tf as string) ? c : [...c, res.tf as string]));
      return res;
    },
    [baseSeconds],
  );

  const remove = useCallback((tf: string) => {
    setCustom((c) => c.filter((x) => x !== tf));
  }, []);

  return { list, custom, add, remove };
}

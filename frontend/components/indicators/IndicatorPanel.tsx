'use client';

import { useMemo, useState } from 'react';
import Modal from '@/components/ui/Modal';
import type { IndicatorDescriptor, IndicatorParamSpec } from '@/types';

export interface IndicatorState {
  enabled: boolean;
  params: Record<string, unknown>;
  settingsOpen?: boolean;
}

export interface IndicatorPanelProps {
  descriptors: IndicatorDescriptor[];
  state: Record<string, IndicatorState>;
  onChange: (id: string, next: IndicatorState) => void;
}

export function ParamField({
  name,
  spec,
  value,
  onChange,
}: {
  name: string;
  spec: IndicatorParamSpec;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  const label = spec.label || name;
  if (spec.type === 'bool') {
    return (
      <label className="flex items-center justify-between gap-2 py-0.5 text-[11px]">
        <span className="text-muted">{label}</span>
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={(e) => onChange(e.target.checked)}
          className="h-3.5 w-3.5 accent-emerald-400"
        />
      </label>
    );
  }
  if (spec.type === 'select') {
    return (
      <label className="flex items-center justify-between gap-2 py-0.5 text-[11px]">
        <span className="text-muted">{label}</span>
        <select
          className="input max-w-[130px]"
          value={String(value ?? '')}
          onChange={(e) => onChange(e.target.value)}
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
  if (spec.type === 'color') {
    return (
      <label className="flex items-center justify-between gap-2 py-0.5 text-[11px]">
        <span className="text-muted">{label}</span>
        <input
          type="color"
          value={String(value ?? '#ffffff')}
          onChange={(e) => onChange(e.target.value)}
          className="h-5 w-10 rounded border border-line bg-transparent"
        />
      </label>
    );
  }
  if (spec.type === 'multiselect') {
    const current = Array.isArray(value) ? (value as string[]) : [];
    return (
      <div className="py-0.5 text-[11px]">
        <div className="text-muted">{label}</div>
        <div className="mt-1 flex flex-wrap gap-1">
          {(spec.options || []).map(([v, l]) => (
            <button
              key={v}
              type="button"
              onClick={() =>
                onChange(current.includes(v) ? current.filter((x) => x !== v) : [...current, v])
              }
              className={`rounded border px-1.5 py-0.5 text-[10px] ${
                current.includes(v)
                  ? 'border-accent/60 bg-accent/10 text-accent'
                  : 'border-line text-muted'
              }`}
            >
              {l}
            </button>
          ))}
        </div>
      </div>
    );
  }
  if (spec.type === 'json') {
    return (
      <label className="block py-0.5 text-[11px]">
        <span className="text-muted">{label}</span>
        <textarea
          className="input mt-1 h-16 w-full font-mono text-[10px]"
          defaultValue={JSON.stringify(value ?? {})}
          onBlur={(e) => {
            try {
              onChange(JSON.parse(e.target.value || '{}'));
            } catch {
              /* keep the previous value on invalid JSON */
            }
          }}
        />
      </label>
    );
  }
  if (spec.type === 'time') {
    return (
      <label className="flex items-center justify-between gap-2 py-0.5 text-[11px]">
        <span className="text-muted">{label}</span>
        <input
          type="time"
          className="input w-[92px]"
          value={String(value ?? '00:00')}
          onChange={(e) => onChange(e.target.value)}
        />
      </label>
    );
  }
  return (
    <label className="flex items-center justify-between gap-2 py-0.5 text-[11px]">
      <span className="text-muted">{label}</span>
      <input
        type="number"
        className="input w-[92px]"
        value={Number(value ?? 0)}
        step={spec.step ?? 1}
        min={spec.min}
        max={spec.max}
        onChange={(e) => onChange(e.target.value === '' ? 0 : Number(e.target.value))}
      />
    </label>
  );
}

export default function IndicatorPanel({ descriptors, state, onChange }: IndicatorPanelProps) {
  const [open, setOpen] = useState<string | null>(null);
  const target = useMemo(
    () => descriptors.find((d) => d.id === open) || null,
    [descriptors, open],
  );
  const targetState = target
    ? state[target.id] || { enabled: false, params: {} }
    : { enabled: false, params: {} };
  const overridden = target
    ? Object.entries(targetState.params || {}).some(
        ([k, v]) => JSON.stringify(v) !== JSON.stringify(target.params[k]?.default),
      )
    : false;

  return (
    <div className="panel">
      <div className="panel-title">
        <span>Indicators</span>
        <span className="chip">{descriptors.length}</span>
      </div>
      <div className="max-h-[320px] overflow-y-auto p-2">
        {descriptors.map((d) => {
          const st = state[d.id] || { enabled: false, params: {} };
          const modified = Object.entries(st.params || {}).some(
            ([k, v]) => JSON.stringify(v) !== JSON.stringify(d.params[k]?.default),
          );
          return (
            <div key={d.id} className="mb-1 flex items-center gap-2 rounded border border-line/60 bg-panel2/40 px-2 py-1.5">
              <input
                type="checkbox"
                checked={st.enabled}
                onChange={(e) => onChange(d.id, { ...st, enabled: e.target.checked })}
                className="h-3.5 w-3.5 accent-emerald-400"
              />
              <span className="flex-1 truncate text-[12px]">{d.name}</span>
              {modified && <span className="chip">modified</span>}
              <span className="font-mono text-[9px] text-muted">v{d.version}</span>
              <button
                type="button"
                className="btn px-1.5 py-0.5 text-[10px]"
                title="Edit parameters"
                onClick={() => setOpen(d.id)}
              >
                ⚙
              </button>
            </div>
          );
        })}
      </div>

      {target && (
        <Modal
          title={`${target.name} — parameters`}
          subtitle={`${target.id} · v${target.version}`}
          onClose={() => setOpen(null)}
          width={620}
          footer={
            <>
              <button
                type="button"
                className="btn"
                disabled={!overridden}
                onClick={() => onChange(target.id, { ...targetState, params: {} })}
              >
                Reset to defaults
              </button>
              <span className="ml-auto text-[10px] text-muted">Esc to close</span>
            </>
          }
        >
          {target.description && (
            <p className="mb-2 text-[11px] leading-snug text-muted">{target.description}</p>
          )}
          {Object.keys(target.params).length === 0 ? (
            <div className="text-[11px] text-muted">This indicator has no parameter.</div>
          ) : (
            <div className="grid grid-cols-1 gap-x-4 md:grid-cols-2">
              {Object.entries(target.params).map(([name, spec]) => (
                <ParamField
                  key={name}
                  name={name}
                  spec={spec}
                  value={targetState.params?.[name] ?? spec.default}
                  onChange={(v) =>
                    onChange(target.id, {
                      ...targetState,
                      params: { ...(targetState.params || {}), [name]: v },
                    })
                  }
                />
              ))}
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}

'use client';

/**
 * Timeframe helpers shared by the chart toolbars.
 *
 * Python stays the source of truth: it only aggregates candles it can really
 * build from the stored data (multiples of the instrument's finest timeframe).
 * These helpers only parse / format the label the user typed, so an invalid
 * request never reaches the API.
 */

export const TF_SECONDS: Record<string, number> = {
  '1s': 1, '5s': 5, '15s': 15, '30s': 30, '1m': 60, '3m': 180, '5m': 300,
  '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400, '1D': 86400, '1W': 604800,
};

const UNIT_SECONDS: Record<string, number> = { s: 1, m: 60, h: 3600, d: 86400, w: 604800 };
const UNIT_SUFFIX: Record<string, string> = { s: 's', m: 'm', h: 'h', d: 'D', w: 'W' };

/** "2m" -> 120, "1D" -> 86400, unknown -> 0. */
export function tfSeconds(tf: string | null | undefined): number {
  if (!tf) return 0;
  const name = String(tf).trim();
  if (TF_SECONDS[name] !== undefined) return TF_SECONDS[name];
  const m = /^(\d+)\s*([smhdw])$/i.exec(name);
  if (!m) return 0;
  return Number(m[1]) * UNIT_SECONDS[m[2].toLowerCase()];
}

/**
 * Validate a user-typed timeframe against the finest data available.
 * Returns the canonical name ("2m", "45s", "3h") or an explanation.
 */
export function parseTimeframe(
  raw: string,
  baseSeconds: number,
): { tf?: string; error?: string } {
  const text = String(raw || '').trim();
  if (!text) return { error: 'entre une durée (45s, 2m, 3h…)' };
  const m = /^(\d+)\s*([smhdw])$/i.exec(text);
  if (!m) return { error: 'format attendu : 45s, 2m, 3h' };
  const n = Number(m[1]);
  const unit = m[2].toLowerCase();
  if (!Number.isFinite(n) || n <= 0) return { error: 'valeur invalide' };
  const tf = `${n}${UNIT_SUFFIX[unit]}`;
  if (TF_SECONDS[tf]) return { tf };
  const secs = n * UNIT_SECONDS[unit];
  const base = baseSeconds > 0 ? baseSeconds : 15;
  if (secs < base) return { error: `plus fin que la donnée source (${base}s)` };
  if (secs % base !== 0) return { error: `multiple de ${base}s attendu` };
  if (secs > 7 * 86400) return { error: 'au-delà d’une semaine' };
  return { tf };
}

/** "2m" -> 120 is already in seconds; this is the label shown in menus. */
export function tfLabel(tf: string): string {
  return tf;
}

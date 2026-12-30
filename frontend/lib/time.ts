/** Time helpers — everything is displayed in New York time. */

const NY_TZ = 'America/New_York';

const partsFmt = new Intl.DateTimeFormat('en-CA', {
  timeZone: NY_TZ,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
});

export function nyParts(ts: number): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of partsFmt.formatToParts(new Date(ts * 1000))) {
    if (p.type !== 'literal') out[p.type] = p.value;
  }
  return out;
}

/** UTC offset (seconds) of New York at a given UTC timestamp. */
export function nyOffset(ts: number): number {
  const p = nyParts(ts);
  const localWall =
    Date.parse(`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}Z`) / 1000;
  return localWall - ts;
}

export function fmtDateTime(ts: number | null | undefined): string {
  if (!ts) return '—';
  const p = nyParts(ts);
  return `${p.day}/${p.month} ${p.hour}:${p.minute}`;
}

export function fmtTime(ts: number | null | undefined): string {
  if (!ts) return '—';
  const p = nyParts(ts);
  return `${p.hour}:${p.minute}:${p.second}`;
}

export function fmtFull(ts: number | null | undefined): string {
  if (!ts) return '—';
  const p = nyParts(ts);
  return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}:${p.second}`;
}

export function tsToDateInput(ts: number): string {
  const p = nyParts(ts);
  return `${p.year}-${p.month}-${p.day}`;
}

/** Midnight New York time of a YYYY-MM-DD date, returned as UTC epoch seconds. */
export function nyDateToTs(date: string): number {
  const utcMidnight = Date.parse(`${date}T00:00:00Z`) / 1000;
  let ts = utcMidnight - nyOffset(utcMidnight);
  ts = utcMidnight - nyOffset(ts);
  return ts;
}

/** Start/end (UTC epoch seconds) of the New York calendar day containing ts. */
export function nyDayBounds(ts: number): [number, number] {
  const off = nyOffset(ts);
  const localMidnight = ts + off - ((ts + off) % 86400);
  const start = localMidnight - off;
  return [start, start + 86400];
}

export function fmtMoney(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—';
  const sign = v < 0 ? '-' : '';
  return `${sign}$${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 2 })}`;
}

export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined) return '—';
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtNumber(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return '—';
  return v.toLocaleString('en-US', { maximumFractionDigits: digits });
}

export function fmtDuration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${(seconds / 3600).toFixed(1)}h`;
}

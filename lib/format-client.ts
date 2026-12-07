// Pure client-side formatting & date helpers.
// 1:1 port of the JS helpers in dashboard.py:
// fmtTokens/fmtCost/fmtDelta*/fmtDateKey/lastNDays/datesBetween/relTime (1042-1140)
// and fmtHm (1741-1746), PALETTE/OTHER_COLOR (1023-1024).

export const PALETTE = ['#5b9bf5', '#f59e0b', '#34d399', '#f472b6', '#a78bfa', '#22d3ee', '#f87171', '#facc15', '#4ade80', '#fb923c', '#94a3b8', '#c084fc'];
export const OTHER_COLOR = '#94a3b8';

export function fmtTokens(v: unknown): string {
  const n = Number(v);
  if (!isFinite(n)) return '0';
  const a = Math.abs(n);
  if (a < 1000) return String(Math.trunc(n));
  if (a < 1000000) return (n / 1000).toFixed(1) + 'K';
  if (a < 1000000000) return (n / 1000000).toFixed(1) + 'M';
  return (n / 1000000000).toFixed(1) + 'B';
}

export function fmtCost(v: unknown): string {
  const n = Number(v);
  if (!isFinite(n)) return '$0.00';
  return '$' + n.toFixed(2);
}

export function fmtDeltaTokens(v: unknown): string {
  const n = Number(v);
  if (!isFinite(n) || n === 0) return '';
  const sign = n > 0 ? '+' : '−';
  return sign + fmtTokens(Math.abs(n));
}

export function fmtDeltaCost(v: unknown): string {
  const n = Number(v);
  if (!isFinite(n) || n === 0) return '';
  const sign = n > 0 ? '+' : '−';
  return sign + '$' + Math.abs(n).toFixed(2);
}

export function fmtDeltaCount(v: unknown): string {
  const n = Number(v);
  if (!isFinite(n) || n === 0) return '';
  return (n > 0 ? '+' : '−') + Math.abs(Math.trunc(n));
}

export function fmtDateKey(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return y + '-' + m + '-' + day;
}

export function lastNDays(n: number, endDateStr?: string | null): string[] {
  let anchor = new Date();
  if (endDateStr) {
    const parts = String(endDateStr).split('-').map(Number);
    if (parts.length === 3 && parts[0] && parts[1] && parts[2]) {
      anchor = new Date(parts[0], parts[1] - 1, parts[2]);
    }
  }
  const out: string[] = [];
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate() - i);
    out.push(fmtDateKey(d));
  }
  return out;
}

export function datesBetween(startStr: string, endStr: string): string[] {
  const p1 = String(startStr).split('-').map(Number);
  const p2 = String(endStr).split('-').map(Number);
  const d1 = new Date(p1[0], p1[1] - 1, p1[2]);
  const d2 = new Date(p2[0], p2[1] - 1, p2[2]);
  const out: string[] = [];
  for (let d = new Date(d1); d <= d2; d.setDate(d.getDate() + 1)) {
    out.push(fmtDateKey(d));
  }
  return out;
}

export function relTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(String(iso).replace(' ', 'T'));
  if (isNaN(d.getTime())) return String(iso);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 0) return 'just now';
  if (diff < 60) return Math.floor(diff) + 's ago';
  if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
  if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
  return Math.floor(diff / 86400) + 'd ago';
}

export function fmtHm(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(String(iso).replace(' ', 'T'));
  if (isNaN(d.getTime())) return String(iso).slice(11, 16) || '—';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

export function modelIndexMap(models: { model: string | null }[] | null | undefined): Map<string, number> {
  const map = new Map<string, number>();
  (models || []).forEach((m, i) => map.set(String(m.model), i));
  return map;
}

export function colorFor(model: string | null | undefined, indexMap: Map<string, number>): string {
  const key = String(model);
  const i = indexMap.has(key) ? indexMap.get(key)! : 0;
  return PALETTE[i % PALETTE.length];
}

// Agentic "agy usage --json" fetch with a 60s TTL cache.
// Port of dashboard.py fetch_antigravity_usage (SECOND definition, L87-112)
// + the /api/antigravity cache/stale logic from make_server (L164-184).
// The subprocess call is injectable (Runner) for tests; default uses execFile.

import { execFile } from 'node:child_process';
import { homedir } from 'node:os';
import { statSync } from 'node:fs';

export const AGY_CACHE_TTL_S = 60;
const AGY_TIMEOUT_MS = 18_000;

export type AgyPayload = {
  available: boolean;
  error?: string;
  fetched_at?: string;
  description?: string;
  groups?: unknown[];
  stale?: boolean;
};

export type RunnerResult = { stdout: string; stderr: string; code: number };
export type Runner = () => Promise<RunnerResult>;
export type Clock = () => number;

function nowStamp(): string {
  const d = new Date();
  const p = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
    `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** shutil.which('agy') or ~/.local/bin/agy if it exists as a file. */
export function findAgyBin(): string | null {
  const pathDirs = (process.env.PATH || '').split(':');
  for (const dir of pathDirs) {
    if (!dir) continue;
    const candidate = `${dir}/agy`;
    try {
      const st = statSync(candidate);
      if (st.isFile()) return candidate;
    } catch { /* keep looking */ }
  }
  const local = `${homedir()}/.local/bin/agy`;
  try {
    if (statSync(local).isFile()) return local;
  } catch { /* missing */ }
  return null;
}

const defaultRunner: Runner = () =>
  new Promise((resolve) => {
    const bin = findAgyBin();
    if (!bin) {
      resolve({ stdout: '', stderr: 'agy CLI not found', code: -1 });
      return;
    }
    execFile(bin, ['usage', '--json'], { timeout: AGY_TIMEOUT_MS }, (err, stdout, stderr) => {
      if (err) {
        // Covers timeout, ENOENT, and nonzero exit — all become error strings.
        const code = (err as unknown as { code?: number }).code;
        resolve({
          stdout: String(stdout ?? ''),
          stderr: String(stderr ?? ''),
          code: typeof code === 'number' ? code : -1,
        });
        return;
      }
      resolve({ stdout: String(stdout ?? ''), stderr: String(stderr ?? ''), code: 0 });
    });
  });

export async function fetchAntigravityUsage(
  runner: Runner = defaultRunner,
  binFinder: () => string | null = findAgyBin,
): Promise<AgyPayload> {
  const bin = binFinder();
  if (!bin) return { available: false, error: 'agy CLI not found' };
  let proc: RunnerResult;
  try {
    proc = await runner();
  } catch (e) {
    return { available: false, error: String((e as Error).message || e) };
  }
  if (proc.code !== 0) {
    const err = (proc.stderr || proc.stdout || '').trim() || `exit ${proc.code}`;
    return { available: false, error: err };
  }
  let raw: Record<string, unknown>;
  try {
    raw = JSON.parse(proc.stdout);
  } catch (e) {
    return { available: false, error: String((e as Error).message || e) };
  }
  const cmdData = ((raw.command as Record<string, unknown>)?.data ?? {}) as Record<string, unknown>;
  return {
    available: true,
    fetched_at: nowStamp(),
    description: (cmdData.description as string) ?? '',
    groups: (cmdData.groups as unknown[]) ?? [],
  };
}

type CacheEntry = { ts: number; payload: AgyPayload };

function cacheSlot(): { entry: CacheEntry | null } {
  const g = globalThis as Record<string, unknown>;
  if (!g.__agyCache) g.__agyCache = { entry: null };
  return g.__agyCache as { entry: CacheEntry | null };
}

export function resetAgyCache(): void {
  cacheSlot().entry = null;
}

export async function getAntigravity(
  force: boolean,
  runner: Runner = defaultRunner,
  clock: Clock = () => Date.now(),
  binFinder: () => string | null = findAgyBin,
): Promise<AgyPayload> {
  const slot = cacheSlot();
  const nowTs = clock();
  if (!force && slot.entry && (nowTs - slot.entry.ts) < AGY_CACHE_TTL_S * 1000) {
    return slot.entry.payload;
  }
  const payload = await fetchAntigravityUsage(runner, binFinder);
  if (payload.available) {
    slot.entry = { ts: clock(), payload };
  } else if (slot.entry) {
    const stale = { ...slot.entry.payload, stale: true, error: payload.error ?? '' };
    return stale;
  }
  return payload;
}

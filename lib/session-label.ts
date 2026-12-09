// Pure session-label helper — junk auto-title fallback (no React imports).
import type { SessionRow } from './types';

/** Matches 1-3 punctuation-only junk characters (single dot, dashes, etc.). */
export const JUNK_TITLE_RE = /^[\s\.\-–—_~#*·•|/\\:,;!?]{1,3}$/;

export function sessionLabel(
  s: Pick<SessionRow, 'title' | 'display_name' | 'model' | 'id' | 'source'>,
  maxLen = 60
): string {
  const clean = (v: string | null | undefined) => {
    const t = (v ?? '').replace(/\s+/g, ' ').trim();
    return t && !JUNK_TITLE_RE.test(t) ? t : null;
  };
  const label =
    clean(s.title) ??
    clean(s.display_name) ??
    clean(s.model) ??
    `${(s.source || 'session')} ${s.id.slice(0, 18)}`;
  return label.length > maxLen ? label.slice(0, maxLen - 1) + '…' : label;
}
// Pure deep-link helpers for the dashboard (no React imports).

/**
 * Consume a `?session=<id>` query param from a location search string.
 * Returns the decoded session id, or null when absent/empty.
 */
export function consumeSessionParam(search: string): string | null {
  const p = new URLSearchParams(search);
  const v = p.get('session');
  return v ? v : null;
}
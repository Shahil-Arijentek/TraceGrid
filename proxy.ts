import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

// GET-only API contract: every /api route answers non-GET with
// 405 {"error": "method not allowed"} + Allow: GET (parity with the
// Python server's _method_not_allowed).
// Next 16 renamed the "middleware" file convention to "proxy"
// (default export, not named `middleware`).
//
// CORS: the fleet widget (widget/fleet-widget.html) and the Hermes desktop
// preview pane load from a non-same-origin context and fetch /api/*. Only
// local origins are allowed — this API exposes local usage data and must not
// be readable by arbitrary websites.
//
// Origin header shapes seen in practice:
//   - "http://127.0.0.1:8787", "http://localhost:3000"  → loopback http(s)
//   - "file://"  or "null" (Chrome sends the literal string "null" for
//     file:// and sandboxed/opaque origins) → local files, always allowed
//   - "app://…", "hermes://…", "atom://…", "electron://…" → desktop shells
const LOCAL_ORIGIN_RE = /^(?:https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?|file:\/\/|null|(?:app|hermes|atom|electron|capacitor):.*)$/i;

function withLocalCors(req: NextRequest, res: NextResponse): NextResponse {
  const origin = req.headers.get('origin');
  // Browsers send Origin on cross-origin fetches; same-origin requests omit it.
  if (origin && LOCAL_ORIGIN_RE.test(origin)) {
    res.headers.set('Access-Control-Allow-Origin', origin);
    res.headers.set('Vary', 'Origin');
  }
  return res;
}

export default function proxy(req: NextRequest) {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    const res = NextResponse.json(
      { error: 'method not allowed' },
      { status: 405, headers: { Allow: 'GET' } }
    );
    return withLocalCors(req, res);
  }
  const res = NextResponse.next();
  return withLocalCors(req, res);
}

export const config = {
  matcher: '/api/:path*',
};

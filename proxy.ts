import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

// GET-only API contract: every /api route answers non-GET with
// 405 {"error": "method not allowed"} + Allow: GET (parity with the
// Python server's _method_not_allowed).
// Next 16 renamed the "middleware" file convention to "proxy"
// (default export, not named `middleware`).
export default function proxy(req: NextRequest) {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    return NextResponse.json(
      { error: 'method not allowed' },
      { status: 405, headers: { Allow: 'GET' } }
    );
  }
  return NextResponse.next();
}

export const config = {
  matcher: '/api/:path*',
};

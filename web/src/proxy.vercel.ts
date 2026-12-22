import { type NextRequest, NextResponse } from "next/server";

/**
 * Only on Vercel: sends API requests on to the server. The browser sees one address, so the
 * sign-in cookie works. The server limits sign-in attempts for each visitor, and trusts the
 * visitor's address only together with the secret.
 */
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const headers = new Headers(request.headers);
  headers.set("x-visitor-ip", request.headers.get("x-real-ip") ?? "");
  headers.set("x-proxy-secret", process.env.PROXY_SECRET ?? "");
  return NextResponse.rewrite(new URL(pathname + search, process.env.BACKEND_URL), { request: { headers } });
}

export const config = { matcher: ["/v1/:path*", "/download/:path*"] };

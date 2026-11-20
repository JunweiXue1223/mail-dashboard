/**
 * Authenticated proxy for /api/v1/* → FastAPI.
 *
 * This is the real access check (src/proxy.ts only redirects pages): it verifies the session,
 * then calls the backend with the server-side API_TOKEN. The browser never sees the token or
 * the backend URL, and the upstream origin is fixed, so a crafted path can't send the token
 * anywhere else.
 */
import { type NextRequest, NextResponse } from "next/server";

import { viewer } from "@/lib/auth/request";

// Interview prep is generated synchronously (web search + one or two LLM calls).
export const maxDuration = 300;

const FORWARD_REQUEST_HEADERS = ["accept", "content-type"];
const FORWARD_RESPONSE_HEADERS = ["content-type", "content-disposition", "cache-control"];

function backendOrigin(): string {
  return new URL(process.env.BACKEND_URL ?? "http://localhost:8000").origin;
}

async function forward(request: NextRequest, ctx: RouteContext<"/api/v1/[...path]">) {
  const v = await viewer(request);
  if (!v.ok) return NextResponse.json({ detail: v.reason }, { status: v.status });

  const { path } = await ctx.params;
  if (path.some((s) => s === "" || s === "." || s === "..")) {
    return NextResponse.json({ detail: "bad path" }, { status: 400 });
  }
  const origin = backendOrigin();
  const url = new URL(`/api/v1/${path.map(encodeURIComponent).join("/")}`, origin);
  url.search = request.nextUrl.search;
  if (url.origin !== origin) return NextResponse.json({ detail: "bad path" }, { status: 400 });

  const headers = new Headers();
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const token = process.env.API_TOKEN;
  if (token) headers.set("X-API-Token", token);

  const hasBody = !["GET", "HEAD"].includes(request.method);
  let upstream: Response;
  try {
    upstream = await fetch(url, {
      method: request.method,
      headers,
      // Buffered rather than streamed: request bodies here are small (JSON, ≤5 MB uploads).
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "Backend unreachable" }, { status: 502 });
  }

  const out = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  return new NextResponse(upstream.body, { status: upstream.status, headers: out });
}

export {
  forward as DELETE,
  forward as GET,
  forward as PATCH,
  forward as POST,
  forward as PUT,
};

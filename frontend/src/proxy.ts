/**
 * Optimistic gate: pages without a valid session redirect to /login. The authoritative
 * check is in the API proxy route (app/api/v1/[...path]), which every data call goes through.
 */
import { type NextRequest, NextResponse } from "next/server";

import { authMode } from "@/lib/auth/config";
import { readSession, SESSION_COOKIE } from "@/lib/auth/session";

export async function proxy(request: NextRequest) {
  const mode = authMode();
  if (mode.kind === "disabled") return NextResponse.next();
  if (mode.kind === "enabled") {
    const email = await readSession(request.cookies.get(SESSION_COOKIE)?.value, mode.config);
    if (email) return NextResponse.next();
  }
  if (request.nextUrl.pathname.startsWith("/api/") || request.nextUrl.pathname === "/health") {
    return NextResponse.json({ detail: "not signed in" }, { status: 401 });
  }
  const login = new URL("/login", request.url);
  login.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
  return NextResponse.redirect(login);
}

export const config = {
  // Everything except sign-in itself, the public privacy policy, and static assets.
  matcher: ["/((?!login|privacy|api/auth|_next/static|_next/image|favicon.ico).*)"],
};

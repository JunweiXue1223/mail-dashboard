import type { NextRequest } from "next/server";

import { authMode } from "./config";
import { readSession, SESSION_COOKIE } from "./session";

/** Public origin for OAuth redirects. APP_URL pins it so a spoofed Host header can't. */
export function appOrigin(request: NextRequest): string {
  return (process.env.APP_URL ?? request.nextUrl.origin).replace(/\/+$/, "");
}

export type Viewer =
  | { ok: true; email: string | null } // email is null when auth is disabled (local dev)
  | { ok: false; status: 401 | 503; reason: string };

/** Authoritative check used by the API proxy and the session endpoint. */
export async function viewer(request: NextRequest): Promise<Viewer> {
  const mode = authMode();
  if (mode.kind === "disabled") return { ok: true, email: null };
  if (mode.kind === "misconfigured") return { ok: false, status: 503, reason: mode.reason };
  const email = await readSession(request.cookies.get(SESSION_COOKIE)?.value, mode.config);
  return email ? { ok: true, email } : { ok: false, status: 401, reason: "not signed in" };
}

import { type NextRequest, NextResponse } from "next/server";

import { authMode } from "@/lib/auth/config";
import { verifiedEmail } from "@/lib/auth/google";
import { appOrigin } from "@/lib/auth/request";
import {
  cookieOptions,
  createSession,
  OAUTH_COOKIE,
  readOAuthState,
  SESSION_COOKIE,
  SESSION_TTL_SECONDS,
} from "@/lib/auth/session";

function toLogin(request: NextRequest, error: string) {
  const url = new URL("/login", appOrigin(request));
  url.searchParams.set("error", error);
  const response = NextResponse.redirect(url);
  response.cookies.delete(OAUTH_COOKIE);
  return response;
}

/** Google redirects here. Check state, verify the ID token, enforce the allowlist. */
export async function GET(request: NextRequest) {
  const mode = authMode();
  if (mode.kind !== "enabled") return toLogin(request, "unavailable");

  const params = request.nextUrl.searchParams;
  const saved = await readOAuthState(request.cookies.get(OAUTH_COOKIE)?.value, mode.config);
  const code = params.get("code");
  if (params.get("error")) return toLogin(request, "cancelled");
  if (!saved || !code || params.get("state") !== saved.state) return toLogin(request, "expired");

  let email: string;
  try {
    email = await verifiedEmail(mode.config, appOrigin(request), code, saved.verifier, saved.nonce);
  } catch (err) {
    console.error("Google sign-in failed:", err instanceof Error ? err.message : err);
    return toLogin(request, "failed");
  }
  if (!mode.config.allowedEmails.has(email)) return toLogin(request, "denied");

  const response = NextResponse.redirect(new URL(saved.next, appOrigin(request)));
  response.cookies.delete(OAUTH_COOKIE);
  response.cookies.set(
    SESSION_COOKIE,
    await createSession(email, mode.config),
    cookieOptions(SESSION_TTL_SECONDS),
  );
  return response;
}

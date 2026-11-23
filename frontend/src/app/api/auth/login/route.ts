import { type NextRequest, NextResponse } from "next/server";

import { authMode } from "@/lib/auth/config";
import { authorizationUrl, randomToken } from "@/lib/auth/google";
import { appOrigin } from "@/lib/auth/request";
import {
  cookieOptions,
  createOAuthState,
  OAUTH_COOKIE,
  OAUTH_TTL_SECONDS,
  safeNext,
} from "@/lib/auth/session";

/** Start Google sign-in. The state, PKCE verifier and nonce ride in a short-lived signed cookie. */
export async function GET(request: NextRequest) {
  const mode = authMode();
  const next = safeNext(request.nextUrl.searchParams.get("next"));
  if (mode.kind === "disabled") return NextResponse.redirect(new URL(next, request.url));
  if (mode.kind === "misconfigured") {
    return NextResponse.json({ detail: `Sign-in unavailable: ${mode.reason}` }, { status: 503 });
  }

  const p = { state: randomToken(), verifier: randomToken(48), nonce: randomToken() };
  const response = NextResponse.redirect(
    await authorizationUrl(mode.config, appOrigin(request), p),
  );
  response.cookies.set(
    OAUTH_COOKIE,
    await createOAuthState({ ...p, next }, mode.config),
    cookieOptions(OAUTH_TTL_SECONDS),
  );
  return response;
}

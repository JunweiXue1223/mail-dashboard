/**
 * Signed, HttpOnly session cookies (HS256 JWTs via jose). No database: the session only
 * says which allowed Google account signed in, and until when.
 */
import { jwtVerify, SignJWT } from "jose";

import type { AuthConfig } from "./config";

export const SESSION_COOKIE = "jt_session";
export const OAUTH_COOKIE = "jt_oauth"; // state, PKCE verifier and nonce during sign-in
export const SESSION_TTL_SECONDS = 7 * 24 * 60 * 60;
export const OAUTH_TTL_SECONDS = 10 * 60;

const ISSUER = "job-tracker";

export const cookieOptions = (maxAge: number) => ({
  httpOnly: true,
  secure: process.env.NODE_ENV === "production",
  sameSite: "lax" as const, // the OAuth callback is a top-level GET from Google
  path: "/",
  maxAge,
});

async function sign(
  payload: Record<string, string>,
  audience: string,
  ttl: number,
  config: AuthConfig,
): Promise<string> {
  return new SignJWT(payload)
    .setProtectedHeader({ alg: "HS256" })
    .setIssuer(ISSUER)
    .setAudience(audience)
    .setIssuedAt()
    .setExpirationTime(`${ttl}s`)
    .sign(config.sessionSecret);
}

async function verify(token: string | undefined, audience: string, config: AuthConfig) {
  if (!token) return null;
  try {
    const { payload } = await jwtVerify(token, config.sessionSecret, {
      issuer: ISSUER,
      audience,
      algorithms: ["HS256"],
    });
    return payload;
  } catch {
    return null; // expired, tampered or signed with an old secret
  }
}

export function createSession(email: string, config: AuthConfig): Promise<string> {
  return sign({ email }, "session", SESSION_TTL_SECONDS, config);
}

/** The signed-in email, or null. Also re-checks the allowlist so removing an email works. */
export async function readSession(
  token: string | undefined,
  config: AuthConfig,
): Promise<string | null> {
  const payload = await verify(token, "session", config);
  const email = typeof payload?.email === "string" ? payload.email : null;
  return email && config.allowedEmails.has(email) ? email : null;
}

export type OAuthState = { state: string; verifier: string; nonce: string; next: string };

export function createOAuthState(s: OAuthState, config: AuthConfig): Promise<string> {
  return sign(s, "oauth", OAUTH_TTL_SECONDS, config);
}

export async function readOAuthState(
  token: string | undefined,
  config: AuthConfig,
): Promise<OAuthState | null> {
  const p = await verify(token, "oauth", config);
  if (!p) return null;
  const { state, verifier, nonce, next } = p;
  if ([state, verifier, nonce, next].some((v) => typeof v !== "string")) return null;
  return { state, verifier, nonce, next } as OAuthState;
}

/** Only same-site relative paths; anything else (//evil.com, https://…) becomes /board. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) {
    return "/board";
  }
  return next;
}

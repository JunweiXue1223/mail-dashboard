/**
 * Google sign-in: OAuth 2.0 authorization code flow with PKCE, scopes "openid email".
 * Only identity is requested here; Gmail access is a separate, backend-only credential.
 */
import { base64url, createRemoteJWKSet, jwtVerify } from "jose";

import type { AuthConfig } from "./config";

const AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth";
const TOKEN_URL = "https://oauth2.googleapis.com/token";
const JWKS = createRemoteJWKSet(new URL("https://www.googleapis.com/oauth2/v3/certs"));

export function randomToken(bytes = 32): string {
  return base64url.encode(crypto.getRandomValues(new Uint8Array(bytes)));
}

async function challenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return base64url.encode(new Uint8Array(digest));
}

export function redirectUri(origin: string): string {
  return `${origin}/api/auth/callback`;
}

export async function authorizationUrl(
  config: AuthConfig,
  origin: string,
  p: { state: string; verifier: string; nonce: string },
): Promise<string> {
  const url = new URL(AUTH_URL);
  url.search = new URLSearchParams({
    client_id: config.clientId,
    redirect_uri: redirectUri(origin),
    response_type: "code",
    scope: "openid email",
    state: p.state,
    nonce: p.nonce,
    code_challenge: await challenge(p.verifier),
    code_challenge_method: "S256",
    prompt: "select_account",
  }).toString();
  return url.toString();
}

/** Exchange the code, verify the ID token, and return the verified email (lower-cased). */
export async function verifiedEmail(
  config: AuthConfig,
  origin: string,
  code: string,
  verifier: string,
  nonce: string,
): Promise<string> {
  const res = await fetch(TOKEN_URL, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code,
      client_id: config.clientId,
      client_secret: config.clientSecret,
      redirect_uri: redirectUri(origin),
      grant_type: "authorization_code",
      code_verifier: verifier,
    }),
    redirect: "error",
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`token exchange failed (${res.status})`);
  const { id_token: idToken } = (await res.json()) as { id_token?: string };
  if (!idToken) throw new Error("no id_token in token response");

  const { payload } = await jwtVerify(idToken, JWKS, {
    issuer: ["https://accounts.google.com", "accounts.google.com"],
    audience: config.clientId,
  });
  if (payload.nonce !== nonce) throw new Error("nonce mismatch");
  if (payload.email_verified !== true || typeof payload.email !== "string") {
    throw new Error("email not verified");
  }
  return payload.email.toLowerCase();
}

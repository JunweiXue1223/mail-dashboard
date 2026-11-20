/**
 * Server-side auth settings, all from environment variables (never NEXT_PUBLIC_*).
 *
 * Sign-in is Google OAuth limited to ALLOWED_EMAILS. When GOOGLE_CLIENT_ID is unset,
 * auth is off, but only under `next dev`: a production build without it fails closed.
 */

export type AuthConfig = {
  clientId: string;
  clientSecret: string;
  allowedEmails: Set<string>;
  sessionSecret: Uint8Array;
};

export type AuthMode =
  | { kind: "disabled" } // local `next dev` without Google settings
  | { kind: "enabled"; config: AuthConfig }
  | { kind: "misconfigured"; reason: string };

export function authMode(): AuthMode {
  const clientId = process.env.GOOGLE_CLIENT_ID ?? "";
  if (!clientId) {
    return process.env.NODE_ENV === "development"
      ? { kind: "disabled" }
      : { kind: "misconfigured", reason: "GOOGLE_CLIENT_ID is not set" };
  }
  const clientSecret = process.env.GOOGLE_CLIENT_SECRET ?? "";
  const secret = process.env.SESSION_SECRET ?? "";
  const allowedEmails = new Set(
    (process.env.ALLOWED_EMAILS ?? "")
      .split(",")
      .map((e) => e.trim().toLowerCase())
      .filter(Boolean),
  );
  if (!clientSecret) return { kind: "misconfigured", reason: "GOOGLE_CLIENT_SECRET is not set" };
  if (secret.length < 32) {
    return { kind: "misconfigured", reason: "SESSION_SECRET must be at least 32 characters" };
  }
  if (allowedEmails.size === 0) {
    return { kind: "misconfigured", reason: "ALLOWED_EMAILS is empty" };
  }
  return {
    kind: "enabled",
    config: {
      clientId,
      clientSecret,
      allowedEmails,
      sessionSecret: new TextEncoder().encode(secret),
    },
  };
}

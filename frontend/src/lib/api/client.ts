import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

/** Same-origin client; app/api/v1/[...path]/route.ts checks the session and forwards to FastAPI. */
export const api = createClient<paths>({ baseUrl: "" });

type S = components["schemas"];
export type Job = S["JobRead"];
export type JobStatus = S["JobStatus"];
export type JobUpdate = S["JobUpdate"];
export type JobCreate = S["JobCreate"];
export type EmailLog = S["EmailLogRead"];
export type EmailLogDetail = S["EmailLogDetail"];
export type EmailCategory = S["EmailCategory"];
export type ProcessingStatus = S["ProcessingStatus"];
export type IngestResult = S["EmailIngestResponse"];
export type InterviewPrep = S["InterviewPrepRead"];
export type UserInfo = S["UserRead"];
export type GmailStatus = S["GmailStatus"];

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** FastAPI errors are {detail: string} or {detail: [{loc, msg}]}. */
function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) =>
        [d.loc?.slice(1).join("."), d.msg].filter(Boolean).join(": "),
      )
      .join("; ");
  }
  return `Request failed (${status})`;
}

/** A 401 from our own API means the session expired: go back through sign-in. */
function toSignInOn401(status: number) {
  if (status !== 401 || typeof window === "undefined") return;
  const here = window.location.pathname + window.location.search;
  if (!window.location.pathname.startsWith("/login")) {
    // A full page load on purpose: it re-runs src/proxy.ts and drops cached private data.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign(`/login?next=${encodeURIComponent(here)}`);
  }
}

/** Turn an openapi-fetch result into data-or-throw, for TanStack Query. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  toSignInOn401(response.status);
  if (!response.ok) throw new ApiError(errorMessage(error, response.status), response.status);
  return data as T;
}

/** Multipart upload (openapi-fetch's JSON body serializer doesn't fit file fields). */
export async function uploadFile<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(path, { method: "POST", body: form });
  const body = await response.json().catch(() => undefined);
  toSignInOn401(response.status);
  if (!response.ok) throw new ApiError(errorMessage(body, response.status), response.status);
  return body as T;
}

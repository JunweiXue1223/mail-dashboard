"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import {
  api,
  type EmailCategory,
  type EmailLog,
  type GmailStatus,
  type IngestResult,
  type InterviewPrep,
  type Job,
  type JobCreate,
  type JobUpdate,
  type ProcessingStatus,
  type UserInfo,
  unwrap,
  uploadFile,
} from "./client";

export const keys = {
  health: ["health"] as const,
  session: ["session"] as const,
  me: ["me"] as const,
  resume: ["resume"] as const,
  jobs: ["jobs"] as const,
  emails: (f: EmailFilters = {}) => ["emails", f] as const,
  email: (id: string) => ["email", id] as const,
  preps: (jobId: string) => ["preps", jobId] as const,
  gmail: ["gmail"] as const,
};

// --- meta / user ---------------------------------------------------------------

export function useHealth() {
  return useQuery({
    queryKey: keys.health,
    queryFn: async () => {
      const r = await fetch("/health");
      if (!r.ok) throw new Error("backend unreachable");
      return (await r.json()) as { status: string; llm: boolean };
    },
    refetchInterval: 30_000,
    retry: false,
  });
}

export type Session = { email: string | null; authEnabled: boolean };

export function useSession() {
  return useQuery({
    queryKey: keys.session,
    queryFn: async () => {
      const r = await fetch("/api/auth/session", { cache: "no-store" });
      if (!r.ok) throw new Error("not signed in");
      return (await r.json()) as Session;
    },
    staleTime: 5 * 60_000,
    retry: false,
  });
}

export function useResume() {
  return useQuery({
    queryKey: keys.resume,
    queryFn: () => unwrap(api.GET("/api/v1/me/resume")),
  });
}

export function useSaveResume() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { text: string } | { file: File }) =>
      "file" in input
        ? uploadFile<UserInfo>("/api/v1/me/resume/file", input.file)
        : unwrap(api.PUT("/api/v1/me/resume", { body: { resume_text: input.text } })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.resume });
      qc.invalidateQueries({ queryKey: keys.me });
    },
  });
}

// --- jobs ----------------------------------------------------------------------

export function useJobs() {
  return useQuery({ queryKey: keys.jobs, queryFn: () => unwrap(api.GET("/api/v1/jobs")) });
}

export function useCreateJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: JobCreate) => unwrap(api.POST("/api/v1/jobs", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.jobs }),
  });
}

/** Optimistic: Kanban moves should not wait for the round trip. */
export function useUpdateJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: JobUpdate }) =>
      unwrap(api.PATCH("/api/v1/jobs/{job_id}", { params: { path: { job_id: id } }, body })),
    onMutate: async ({ id, body }) => {
      await qc.cancelQueries({ queryKey: keys.jobs });
      const previous = qc.getQueryData<Job[]>(keys.jobs);
      qc.setQueryData<Job[]>(keys.jobs, (jobs) =>
        jobs?.map((j) => (j.id === id ? ({ ...j, ...body } as Job) : j)),
      );
      return { previous };
    },
    onError: (_err, _vars, ctx) => qc.setQueryData(keys.jobs, ctx?.previous),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.jobs }),
  });
}

export function useDeleteJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/jobs/{job_id}", { params: { path: { job_id: id } } })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.jobs });
      qc.invalidateQueries({ queryKey: ["emails"] });
    },
  });
}

// --- interview prep ------------------------------------------------------------

export function usePreps(jobId: string | null) {
  return useQuery({
    queryKey: keys.preps(jobId ?? ""),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/jobs/{job_id}/interview-prep", {
          params: { path: { job_id: jobId! } },
        }),
      ),
    enabled: !!jobId,
  });
}

export function useGeneratePrep(jobId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/jobs/{job_id}/interview-prep", {
          params: { path: { job_id: jobId } },
        }),
      ),
    onSuccess: (prep) =>
      qc.setQueryData<InterviewPrep[]>(keys.preps(jobId), (old) => [prep, ...(old ?? [])]),
  });
}

export function useSaveNotes(jobId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ prepId, notes }: { prepId: string; notes: Record<string, string> }) =>
      unwrap(
        api.PATCH("/api/v1/interview-preps/{prep_id}/notes", {
          params: { path: { prep_id: prepId } },
          body: { notes },
        }),
      ),
    onSuccess: (prep) =>
      qc.setQueryData<InterviewPrep[]>(keys.preps(jobId), (old) =>
        old?.map((p) => (p.id === prep.id ? prep : p)),
      ),
  });
}

// --- emails --------------------------------------------------------------------

export type EmailFilters = {
  category?: EmailCategory;
  processing_status?: ProcessingStatus;
  job_id?: string;
  limit?: number;
};

/**
 * Polls every 2s while any listed email is still pending. When one finishes, jobs and
 * preps are refetched too, since the pipeline may have moved a card or made a prep.
 */
export function useEmails(filters: EmailFilters = {}) {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: keys.emails(filters),
    queryFn: () => unwrap(api.GET("/api/v1/emails", { params: { query: filters } })),
    refetchInterval: (q) =>
      q.state.data?.some((e) => e.processing_status === "pending") ? 2000 : false,
  });

  const pending = useRef<Set<string>>(new Set());
  useEffect(() => {
    const now = new Set(
      (query.data ?? []).filter((e) => e.processing_status === "pending").map((e) => e.id),
    );
    const finished = [...pending.current].some((id) => !now.has(id));
    pending.current = now;
    if (finished) {
      qc.invalidateQueries({ queryKey: keys.jobs });
      qc.invalidateQueries({ queryKey: ["preps"] });
    }
  }, [query.data, qc]);

  return query;
}

export function useEmail(id: string | null) {
  return useQuery({
    queryKey: keys.email(id ?? ""),
    queryFn: () =>
      unwrap(api.GET("/api/v1/emails/{email_id}", { params: { path: { email_id: id! } } })),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data?.processing_status === "pending" ? 2000 : false),
  });
}

export function useImportEmails() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (files: File[]) => {
      const results: IngestResult[] = [];
      for (const f of files) results.push(await uploadFile("/api/v1/emails/ingest/eml", f));
      return results;
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["emails"] }),
  });
}

export function useRetryFailed() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/emails/retry-failed")),
    onSettled: () => qc.invalidateQueries({ queryKey: ["emails"] }),
  });
}

export function useReprocessEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reset }: { id: string; reset: boolean }) =>
      unwrap(
        api.POST("/api/v1/emails/{email_id}/reprocess", {
          params: { path: { email_id: id }, query: { reset } },
        }),
      ),
    onSuccess: (_r, { id }) => {
      qc.invalidateQueries({ queryKey: keys.email(id) });
      qc.invalidateQueries({ queryKey: ["emails"] });
    },
  });
}

// --- gmail -----------------------------------------------------------------------

/** Polls fast while a sync runs; when it finishes, the feed and board refresh. */
export function useGmailStatus() {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: keys.gmail,
    queryFn: () => unwrap(api.GET("/api/v1/gmail/status")),
    refetchInterval: (q) => (q.state.data?.running ? 1500 : 60_000),
  });
  const wasRunning = useRef(false);
  useEffect(() => {
    const running = !!query.data?.running;
    if (wasRunning.current && !running) {
      qc.invalidateQueries({ queryKey: ["emails"] });
      qc.invalidateQueries({ queryKey: keys.jobs });
    }
    wasRunning.current = running;
  }, [query.data?.running, qc]);
  return query;
}

export function useGmailSync() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (full: boolean = false) =>
      unwrap(api.POST("/api/v1/gmail/sync", { params: { query: { full } } })),
    onSuccess: (status) => qc.setQueryData<GmailStatus>(keys.gmail, status),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.gmail }),
  });
}

export type { EmailLog };

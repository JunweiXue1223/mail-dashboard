import type { EmailCategory, JobStatus, ProcessingStatus } from "@/lib/api/client";

/** Kanban columns, in pipeline order. */
export const STATUSES: { value: JobStatus; label: string; dot: string }[] = [
  { value: "applied", label: "Applied", dot: "bg-slate-400" },
  { value: "oa", label: "OA", dot: "bg-sky-500" },
  { value: "interview", label: "Interview", dot: "bg-violet-500" },
  { value: "offer", label: "Offer", dot: "bg-emerald-500" },
  { value: "rejected", label: "Rejected", dot: "bg-rose-400" },
];

export const statusLabel = (s: JobStatus) => STATUSES.find((x) => x.value === s)?.label ?? s;

export const CATEGORIES: { value: EmailCategory; label: string; className: string }[] = [
  {
    value: "job_hunt",
    label: "Job",
    className: "bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200",
  },
  {
    value: "housing",
    label: "Housing",
    className: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200",
  },
  {
    value: "personal",
    label: "Personal",
    className: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200",
  },
  {
    value: "promotional",
    label: "Promo",
    className: "bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300",
  },
  {
    value: "spam",
    label: "Spam",
    className: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200",
  },
];

export const category = (c: EmailCategory) => CATEGORIES.find((x) => x.value === c)!;

export const PROCESSING: Record<ProcessingStatus, string> = {
  pending: "Processing",
  done: "Done",
  failed: "Failed",
};

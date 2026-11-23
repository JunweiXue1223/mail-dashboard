"use client";

import { useDraggable } from "@dnd-kit/core";
import { format, formatDistanceToNowStrict, isPast } from "date-fns";
import { AlertCircle, CalendarClock } from "lucide-react";

import type { Job } from "@/lib/api/client";
import { cn } from "@/lib/utils";

export function Deadline({ at, className }: { at: string; className?: string }) {
  const date = new Date(at);
  const past = isPast(date);
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 text-xs",
        past ? "text-muted-foreground line-through" : "text-foreground",
        className,
      )}
      title={format(date, "PPpp")}
    >
      <CalendarClock className="size-3.5" />
      {format(date, "MMM d, HH:mm")}
      {!past && (
        <span className="text-muted-foreground">
          · in {formatDistanceToNowStrict(date)}
        </span>
      )}
    </span>
  );
}

export function JobCardBody({ job }: { job: Job }) {
  return (
    <>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate font-medium">{job.company_name}</div>
          <div className="truncate text-sm text-muted-foreground">{job.position_title}</div>
        </div>
        {job.action_required && (
          <AlertCircle className="mt-0.5 size-4 shrink-0 text-amber-500" aria-label="Action needed" />
        )}
      </div>
      {job.action_summary && (
        <p className="mt-2 line-clamp-2 text-xs text-muted-foreground">{job.action_summary}</p>
      )}
      {job.deadline_at && <Deadline at={job.deadline_at} className="mt-2" />}
    </>
  );
}

export function JobCard({ job, onOpen }: { job: Job; onOpen: (id: string) => void }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: job.id,
    data: { status: job.current_status },
  });
  return (
    <button
      ref={setNodeRef}
      type="button"
      onClick={() => onOpen(job.id)}
      style={transform ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` } : undefined}
      className={cn(
        "w-full cursor-grab rounded-lg border bg-card p-3 text-left shadow-xs transition-shadow hover:shadow-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none active:cursor-grabbing",
        isDragging && "relative z-50 opacity-90 shadow-lg",
      )}
      {...listeners}
      {...attributes}
    >
      <JobCardBody job={job} />
    </button>
  );
}

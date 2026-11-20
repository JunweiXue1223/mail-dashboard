"use client";

import {
  DndContext,
  type DragEndEvent,
  KeyboardSensor,
  PointerSensor,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { toast } from "sonner";

import type { Job, JobStatus } from "@/lib/api/client";
import { useUpdateJob } from "@/lib/api/hooks";
import { STATUSES, statusLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";

import { JobCard } from "./job-card";

function Column({
  status,
  label,
  dot,
  jobs,
  onOpen,
}: {
  status: JobStatus;
  label: string;
  dot: string;
  jobs: Job[];
  onOpen: (id: string) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: status });
  return (
    <section
      ref={setNodeRef}
      aria-label={`${label} column`}
      className={cn(
        "flex min-h-64 w-72 shrink-0 flex-col rounded-xl border bg-muted/50 p-2 transition-colors md:w-auto md:min-w-0 md:flex-1",
        isOver && "border-primary/40 bg-primary/5",
      )}
    >
      <header className="flex items-center gap-2 px-1.5 pt-1 pb-2.5 text-sm font-medium">
        <span className={cn("size-2 rounded-full", dot)} />
        {label}
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">{jobs.length}</span>
      </header>
      <div className="flex flex-1 flex-col gap-2">
        {jobs.map((job) => (
          <JobCard key={job.id} job={job} onOpen={onOpen} />
        ))}
        {jobs.length === 0 && (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">Drop a card here</p>
        )}
      </div>
    </section>
  );
}

export function KanbanBoard({ jobs, onOpen }: { jobs: Job[]; onOpen: (id: string) => void }) {
  const update = useUpdateJob();
  // A small drag threshold keeps a plain click working as "open".
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );

  function onDragEnd({ active, over }: DragEndEvent) {
    const to = over?.id as JobStatus | undefined;
    if (!to || active.data.current?.status === to) return;
    update.mutate(
      { id: String(active.id), body: { current_status: to } },
      {
        onSuccess: (job) => toast.success(`${job.company_name} → ${statusLabel(to)}`),
        onError: (e) => toast.error(`Couldn't move card: ${e.message}`),
      },
    );
  }

  return (
    <DndContext sensors={sensors} onDragEnd={onDragEnd}>
      <div className="-mx-4 flex gap-3 overflow-x-auto px-4 pb-2 md:mx-0 md:px-0">
        {STATUSES.map((s) => (
          <Column
            key={s.value}
            status={s.value}
            label={s.label}
            dot={s.dot}
            jobs={jobs.filter((j) => j.current_status === s.value)}
            onOpen={onOpen}
          />
        ))}
      </div>
    </DndContext>
  );
}

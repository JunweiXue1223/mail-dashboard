"use client";

import { format } from "date-fns";
import { AlertCircle, Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { CategoryBadge } from "@/components/emails/badges";
import { PrepPanel } from "@/components/prep/prep-panel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { Job } from "@/lib/api/client";
import { useDeleteJob, useEmails, useJobs, useUpdateJob } from "@/lib/api/hooks";

import { Deadline } from "./job-card";
import { StatusSelect } from "./status-select";

function EditTitle({ job, onDone }: { job: Job; onDone: () => void }) {
  const update = useUpdateJob();
  return (
    <form
      className="flex flex-col gap-2 pr-8"
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        update.mutate(
          {
            id: job.id,
            body: {
              company_name: String(f.get("company")),
              position_title: String(f.get("title")),
            },
          },
          { onSuccess: onDone, onError: (err) => toast.error(err.message) },
        );
      }}
    >
      <Input name="company" defaultValue={job.company_name} required aria-label="Company" />
      <Input name="title" defaultValue={job.position_title} required aria-label="Role" />
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={update.isPending}>
          Save
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function JobEmails({ jobId }: { jobId: string }) {
  const { data, isPending } = useEmails({ job_id: jobId });
  if (isPending) return <Skeleton className="h-24" />;
  if (!data?.length) {
    return <p className="text-sm text-muted-foreground">No emails linked (added by hand).</p>;
  }
  return (
    <ul className="divide-y rounded-lg border">
      {data.map((e) => (
        <li key={e.id}>
          <Link
            href={`/emails?email=${e.id}`}
            className="flex items-center gap-3 px-3 py-2.5 text-sm hover:bg-muted/60"
          >
            {e.category && <CategoryBadge category={e.category} />}
            <span className="min-w-0 flex-1 truncate">{e.subject ?? "(no subject)"}</span>
            <span className="shrink-0 text-xs text-muted-foreground">
              {format(new Date(e.received_at), "MMM d")}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function JobDetail({ job, onClose }: { job: Job; onClose: () => void }) {
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const update = useUpdateJob();
  const remove = useDeleteJob();

  return (
    <>
      <SheetHeader className="border-b">
        {editing ? (
          <EditTitle job={job} onDone={() => setEditing(false)} />
        ) : (
          <div className="flex items-start gap-2 pr-8">
            <div className="min-w-0">
              <SheetTitle className="text-lg">{job.company_name}</SheetTitle>
              <SheetDescription>{job.position_title}</SheetDescription>
            </div>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Edit company and role"
              onClick={() => setEditing(true)}
            >
              <Pencil />
            </Button>
          </div>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <StatusSelect
            value={job.current_status}
            onChange={(s) =>
              update.mutate(
                { id: job.id, body: { current_status: s } },
                { onError: (e) => toast.error(e.message) },
              )
            }
          />
          {job.deadline_at && <Deadline at={job.deadline_at} />}
          <Button
            variant={confirmDelete ? "destructive" : "ghost"}
            size="sm"
            className="ml-auto"
            disabled={remove.isPending}
            onBlur={() => setConfirmDelete(false)}
            onClick={() => {
              if (!confirmDelete) return setConfirmDelete(true);
              remove.mutate(job.id, {
                onSuccess: () => {
                  toast.success(`Deleted ${job.company_name}`);
                  onClose();
                },
                onError: (e) => toast.error(e.message),
              });
            }}
          >
            <Trash2 />
            {confirmDelete ? "Confirm delete" : "Delete"}
          </Button>
        </div>
        {job.action_summary && (
          <p className="mt-2 flex items-start gap-1.5 text-sm">
            {job.action_required && (
              <AlertCircle className="mt-0.5 size-4 shrink-0 text-amber-500" />
            )}
            {job.action_summary}
          </p>
        )}
      </SheetHeader>

      <Tabs defaultValue="prep" className="px-4 pb-6">
        <TabsList>
          <TabsTrigger value="prep">Interview prep</TabsTrigger>
          <TabsTrigger value="emails">Emails</TabsTrigger>
        </TabsList>
        <TabsContent value="prep" className="pt-3">
          <PrepPanel job={job} />
        </TabsContent>
        <TabsContent value="emails" className="pt-3">
          <JobEmails jobId={job.id} />
        </TabsContent>
      </Tabs>
    </>
  );
}

export function JobSheet({ jobId, onClose }: { jobId: string | null; onClose: () => void }) {
  const { data: jobs, isPending } = useJobs();
  const job = jobs?.find((j) => j.id === jobId);
  return (
    <Sheet open={!!jobId} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 overflow-y-auto data-[side=right]:sm:max-w-2xl">
        {job ? (
          <JobDetail key={job.id} job={job} onClose={onClose} />
        ) : (
          <SheetHeader>
            <SheetTitle>{isPending ? "Loading…" : "Job not found"}</SheetTitle>
            <SheetDescription>
              {isPending ? "" : "It may have been deleted."}
            </SheetDescription>
          </SheetHeader>
        )}
      </SheetContent>
    </Sheet>
  );
}

"use client";

import { KanbanSquare, Rows3 } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { AddJobDialog } from "@/components/jobs/add-job-dialog";
import { JobSheet } from "@/components/jobs/job-sheet";
import { JobsTable } from "@/components/jobs/jobs-table";
import { KanbanBoard } from "@/components/jobs/kanban-board";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useJobs } from "@/lib/api/hooks";

export function BoardView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const view = params.get("view") === "table" ? "table" : "board";
  const jobId = params.get("job");
  const { data: jobs, isPending, isError, error } = useJobs();

  function setParam(key: string, value: string | null) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }
  const open = (id: string) => setParam("job", id);
  const actionCount = jobs?.filter((j) => j.action_required).length ?? 0;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h1 className="text-xl font-semibold">Applications</h1>
          <p className="text-sm text-muted-foreground">
            {jobs ? `${jobs.length} tracked` : " "}
            {actionCount > 0 && ` · ${actionCount} need action`}
          </p>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <Tabs value={view} onValueChange={(v) => setParam("view", v === "table" ? "table" : null)}>
            <TabsList>
              <TabsTrigger value="board" aria-label="Board view">
                <KanbanSquare /> Board
              </TabsTrigger>
              <TabsTrigger value="table" aria-label="Table view">
                <Rows3 /> Table
              </TabsTrigger>
            </TabsList>
          </Tabs>
          <AddJobDialog />
        </div>
      </div>

      {isError ? (
        <Alert variant="destructive">
          <AlertTitle>Couldn&apos;t load jobs</AlertTitle>
          <AlertDescription>{error.message}. Is the backend running on port 8000?</AlertDescription>
        </Alert>
      ) : isPending ? (
        <div className="flex gap-3">
          {Array.from({ length: 5 }, (_, i) => (
            <Skeleton key={i} className="h-72 flex-1 rounded-xl" />
          ))}
        </div>
      ) : jobs.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-16 text-center">
          <KanbanSquare className="size-8 text-muted-foreground" />
          <div>
            <p className="font-medium">No applications yet</p>
            <p className="text-sm text-muted-foreground">
              Import job emails and they&apos;ll land here, or add one by hand.
            </p>
          </div>
          <Link href="/emails" className={buttonVariants({ variant: "outline" })}>
            Import emails
          </Link>
        </div>
      ) : view === "table" ? (
        <JobsTable jobs={jobs} onOpen={open} />
      ) : (
        <KanbanBoard jobs={jobs} onOpen={open} />
      )}

      <JobSheet jobId={jobId} onClose={() => setParam("job", null)} />
    </div>
  );
}

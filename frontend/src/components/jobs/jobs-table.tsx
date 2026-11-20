"use client";

import { formatDistanceToNowStrict } from "date-fns";
import { AlertCircle } from "lucide-react";
import { toast } from "sonner";

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { Job } from "@/lib/api/client";
import { useUpdateJob } from "@/lib/api/hooks";

import { Deadline } from "./job-card";
import { StatusSelect } from "./status-select";

export function JobsTable({ jobs, onOpen }: { jobs: Job[]; onOpen: (id: string) => void }) {
  const update = useUpdateJob();
  return (
    <div className="overflow-x-auto rounded-xl border bg-card">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Company</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Next step</TableHead>
            <TableHead className="text-right">Updated</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {jobs.map((job) => (
            <TableRow key={job.id} className="cursor-pointer" onClick={() => onOpen(job.id)}>
              <TableCell className="font-medium">{job.company_name}</TableCell>
              <TableCell>{job.position_title}</TableCell>
              <TableCell onClick={(e) => e.stopPropagation()}>
                <StatusSelect
                  size="sm"
                  value={job.current_status}
                  onChange={(s) =>
                    update.mutate(
                      { id: job.id, body: { current_status: s } },
                      { onError: (e) => toast.error(e.message) },
                    )
                  }
                />
              </TableCell>
              <TableCell className="max-w-72">
                <div className="flex flex-col gap-1">
                  {job.action_summary && (
                    <span className="flex items-center gap-1 truncate text-sm">
                      {job.action_required && (
                        <AlertCircle className="size-3.5 shrink-0 text-amber-500" />
                      )}
                      {job.action_summary}
                    </span>
                  )}
                  {job.deadline_at && <Deadline at={job.deadline_at} />}
                  {!job.action_summary && !job.deadline_at && (
                    <span className="text-muted-foreground">—</span>
                  )}
                </div>
              </TableCell>
              <TableCell className="text-right text-muted-foreground">
                {formatDistanceToNowStrict(new Date(job.updated_at), { addSuffix: true })}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

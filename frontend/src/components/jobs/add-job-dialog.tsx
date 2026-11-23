"use client";

import { Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { JobStatus } from "@/lib/api/client";
import { useCreateJob } from "@/lib/api/hooks";

import { StatusSelect } from "./status-select";

export function AddJobDialog() {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<JobStatus>("applied");
  const create = useCreateJob();

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    create.mutate(
      {
        company_name: String(form.get("company")),
        position_title: String(form.get("title")),
        current_status: status,
        action_required: false,
      },
      {
        onSuccess: (job) => {
          toast.success(`Added ${job.company_name}`);
          setOpen(false);
          setStatus("applied");
        },
        onError: (err) => toast.error(err.message),
      },
    );
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button />}>
        <Plus /> Add job
      </DialogTrigger>
      <DialogContent>
        <form onSubmit={onSubmit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Add an application</DialogTitle>
            <DialogDescription>
              For applications without an email yet. Later emails about it attach automatically.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="company">Company</Label>
            <Input id="company" name="company" required maxLength={255} autoFocus />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="title">Role</Label>
            <Input id="title" name="title" required maxLength={255} />
          </div>
          <div className="grid gap-2">
            <Label>Status</Label>
            <StatusSelect value={status} onChange={setStatus} />
          </div>
          <DialogFooter>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? "Adding…" : "Add"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

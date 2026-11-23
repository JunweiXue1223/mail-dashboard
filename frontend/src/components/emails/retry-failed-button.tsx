"use client";

import { RotateCcw } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useEmails, useRetryFailed } from "@/lib/api/hooks";

/** Shown only when some emails failed (usually an AI rate limit); re-runs all of them. */
export function RetryFailedButton() {
  const { data: failed } = useEmails({ processing_status: "failed", limit: 200 });
  const retry = useRetryFailed();
  if (!failed?.length) return null;
  return (
    <Button
      variant="outline"
      disabled={retry.isPending}
      onClick={() =>
        retry.mutate(undefined, {
          onSuccess: (r) => toast.success(`Retrying ${r.queued} email${r.queued === 1 ? "" : "s"}`),
          onError: (e) => toast.error(e.message),
        })
      }
    >
      <RotateCcw /> Retry {failed.length} failed
    </Button>
  );
}

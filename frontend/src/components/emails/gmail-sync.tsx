"use client";

import { formatDistanceToNowStrict } from "date-fns";
import { Loader2, Mail, RefreshCw } from "lucide-react";
import { useEffect, useRef } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useGmailStatus, useGmailSync } from "@/lib/api/hooks";

/** "Sync Gmail" button plus a one-line status; toasts the outcome when a sync finishes. */
export function GmailSync() {
  const { data: status } = useGmailStatus();
  const sync = useGmailSync();
  const running = !!status?.running || sync.isPending;

  const wasRunning = useRef(false);
  useEffect(() => {
    if (!status) return;
    const result = status.last_result;
    if (wasRunning.current && !status.running && result) {
      if (result.error) toast.error(`Gmail sync failed: ${result.error}`);
      else
        toast.success(
          result.new
            ? `Synced ${result.new} new email${result.new === 1 ? "" : "s"} from Gmail`
            : "Gmail is up to date",
        );
    }
    wasRunning.current = status.running;
  }, [status]);

  if (!status) return null;

  if (!status.authorized || !status.configured) {
    return (
      <Tooltip>
        <TooltipTrigger render={<span />}>
          <Button variant="outline" disabled>
            <Mail /> Gmail not connected
          </Button>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">{status.hint}</TooltipContent>
      </Tooltip>
    );
  }

  const last = status.last_synced_at
    ? `Synced ${formatDistanceToNowStrict(new Date(status.last_synced_at), { addSuffix: true })}`
    : "Never synced";

  return (
    <div className="flex items-center gap-3">
      <span className="hidden text-xs text-muted-foreground sm:inline" aria-live="polite">
        {running ? "Fetching and classifying…" : last}
      </span>
      <Button
        variant="outline"
        disabled={running}
        onClick={() =>
          sync.mutate(false, { onError: (e) => toast.error(e.message) })
        }
      >
        {running ? <Loader2 className="animate-spin" /> : <RefreshCw />}
        {running ? "Syncing…" : "Sync Gmail"}
      </Button>
    </div>
  );
}

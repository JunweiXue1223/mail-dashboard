"use client";

import { format } from "date-fns";
import { Inbox } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { CategoryBadge, ProcessingBadge } from "@/components/emails/badges";
import { EmailSheet } from "@/components/emails/email-sheet";
import { GmailSync } from "@/components/emails/gmail-sync";
import { ImportEmailsButton } from "@/components/emails/import-button";
import { RetryFailedButton } from "@/components/emails/retry-failed-button";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { EmailCategory } from "@/lib/api/client";
import { useEmails } from "@/lib/api/hooks";
import { CATEGORIES } from "@/lib/labels";

const PAGE_SIZE = 200;

function senderName(sender: string | null) {
  if (!sender) return "Unknown";
  return sender.replace(/\s*<[^>]+>\s*$/, "").replace(/^"|"$/g, "") || sender;
}

export function EmailsView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const category = (params.get("category") as EmailCategory | null) ?? undefined;
  const emailId = params.get("email");
  const { data: emails, isPending, isError, error } = useEmails({ category, limit: PAGE_SIZE });

  function setParam(key: string, value: string | null) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h1 className="text-xl font-semibold">Email log</h1>
          <p className="text-sm text-muted-foreground">
            Every ingested email and how it was classified.
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <RetryFailedButton />
          <GmailSync />
          <ImportEmailsButton />
        </div>
      </div>

      <Tabs
        value={category ?? "all"}
        onValueChange={(v) => setParam("category", v === "all" ? null : String(v))}
      >
        <TabsList className="flex-wrap">
          <TabsTrigger value="all">All</TabsTrigger>
          {CATEGORIES.map((c) => (
            <TabsTrigger key={c.value} value={c.value}>
              {c.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {isError ? (
        <Alert variant="destructive">
          <AlertTitle>Couldn&apos;t load emails</AlertTitle>
          <AlertDescription>{error.message}</AlertDescription>
        </Alert>
      ) : isPending ? (
        <Skeleton className="h-64 rounded-xl" />
      ) : emails.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-16 text-center">
          <Inbox className="size-8 text-muted-foreground" />
          <div>
            <p className="font-medium">{category ? "Nothing in this category" : "No emails yet"}</p>
            <p className="max-w-md text-sm text-muted-foreground">
              Click Sync Gmail, import .eml files (in Gmail: ⋮ → Download message), or POST them
              to <code className="rounded bg-muted px-1">/api/v1/emails/ingest</code>.
            </p>
          </div>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-card">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-28">Received</TableHead>
                <TableHead className="w-48">From</TableHead>
                <TableHead>Subject</TableHead>
                <TableHead className="w-40">Tags</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {emails.map((e) => (
                <TableRow
                  key={e.id}
                  className="cursor-pointer"
                  data-state={e.id === emailId ? "selected" : undefined}
                  onClick={() => setParam("email", e.id)}
                >
                  <TableCell className="text-muted-foreground tabular-nums">
                    {format(new Date(e.received_at), "MMM d, HH:mm")}
                  </TableCell>
                  <TableCell className="max-w-48 truncate" title={e.sender ?? undefined}>
                    {senderName(e.sender)}
                  </TableCell>
                  <TableCell className="max-w-md truncate">
                    {e.subject ?? <span className="text-muted-foreground">(no subject)</span>}
                    {e.extraction && (
                      <span className="ml-2 text-xs text-muted-foreground">
                        {e.extraction.company_name} · {e.extraction.status.replaceAll("_", " ")}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <div className="flex gap-1.5">
                      {e.category && <CategoryBadge category={e.category} />}
                      <ProcessingBadge status={e.processing_status} />
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      <EmailSheet emailId={emailId} onClose={() => setParam("email", null)} />
    </div>
  );
}

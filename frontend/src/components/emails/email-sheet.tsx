"use client";

import { format } from "date-fns";
import { ArrowRight, ExternalLink, RotateCcw } from "lucide-react";
import Link from "next/link";
import { toast } from "sonner";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import type { EmailLogDetail } from "@/lib/api/client";
import { useEmail, useReprocessEmail } from "@/lib/api/hooks";

import { CategoryBadge, ProcessingBadge } from "./badges";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

function Extraction({ email }: { email: EmailLogDetail }) {
  const x = email.extraction;
  if (!x) return null;
  return (
    <section className="rounded-lg border bg-card p-3">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Extracted</h3>
        {email.job_id && (
          <Link
            href={`/board?job=${email.job_id}`}
            className={buttonVariants({ variant: "ghost", size: "sm" })}
          >
            Open job <ArrowRight />
          </Link>
        )}
      </div>
      <dl className="grid grid-cols-2 gap-3">
        <Field label="Company">{x.company_name}</Field>
        <Field label="Role">{x.position_title}</Field>
        <Field label="Signal">{x.status.replaceAll("_", " ")}</Field>
        <Field label="Action needed">{x.action_required ? "Yes" : "No"}</Field>
        {x.action_summary && (
          <div className="col-span-2">
            <Field label="Next step">{x.action_summary}</Field>
          </div>
        )}
        {x.deadline_or_interview_time && (
          <Field label="Deadline / interview">
            {format(new Date(x.deadline_or_interview_time), "PPp")}
          </Field>
        )}
      </dl>
    </section>
  );
}

export function EmailSheet({ emailId, onClose }: { emailId: string | null; onClose: () => void }) {
  const { data: email, isPending, isError } = useEmail(emailId);
  const reprocess = useReprocessEmail();

  function run(reset: boolean) {
    if (!email) return;
    reprocess.mutate(
      { id: email.id, reset },
      {
        onSuccess: () => toast.success(reset ? "Re-classifying from scratch" : "Retrying"),
        onError: (e) => toast.error(e.message),
      },
    );
  }

  return (
    <Sheet open={!!emailId} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full overflow-y-auto data-[side=right]:sm:max-w-xl">
        {isPending ? (
          <div className="flex flex-col gap-3 p-4">
            <SheetTitle className="sr-only">Loading email</SheetTitle>
            <Skeleton className="h-6 w-2/3" />
            <Skeleton className="h-40" />
          </div>
        ) : isError || !email ? (
          <SheetHeader>
            <SheetTitle>Email not found</SheetTitle>
          </SheetHeader>
        ) : (
          <>
            <SheetHeader className="border-b pr-10">
              <SheetTitle className="text-base">{email.subject ?? "(no subject)"}</SheetTitle>
              <SheetDescription className="break-all">{email.sender ?? "Unknown sender"}</SheetDescription>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                {email.category && <CategoryBadge category={email.category} />}
                <ProcessingBadge status={email.processing_status} />
                {format(new Date(email.received_at), "PPp")}
              </div>
            </SheetHeader>

            <div className="flex flex-col gap-4 px-4 pb-6">
              {email.error && (
                <Alert variant={email.processing_status === "failed" ? "destructive" : "default"}>
                  <AlertTitle>
                    {email.processing_status === "failed" ? "Processing failed" : "Note"}
                  </AlertTitle>
                  <AlertDescription>{email.error}</AlertDescription>
                </Alert>
              )}

              <Extraction email={email} />

              <section>
                <h3 className="mb-1.5 text-sm font-semibold">Cleaned text</h3>
                <p className="mb-2 text-xs text-muted-foreground">
                  What the model saw: markup, quoted replies and signatures removed; long numbers
                  masked.
                </p>
                <pre className="max-h-96 overflow-auto rounded-lg border bg-muted/40 p-3 font-sans text-sm whitespace-pre-wrap">
                  {email.cleaned_body || "(empty)"}
                </pre>
              </section>

              <div className="flex flex-wrap gap-2">
                {email.gmail_id && (
                  <a
                    href={`https://mail.google.com/mail/u/0/#all/${email.gmail_id}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={buttonVariants({ variant: "outline", size: "sm" })}
                  >
                    <ExternalLink /> Open in Gmail
                  </a>
                )}
                <Button variant="outline" size="sm" onClick={() => run(false)} disabled={reprocess.isPending}>
                  <RotateCcw /> Retry
                </Button>
                <Button variant="ghost" size="sm" onClick={() => run(true)} disabled={reprocess.isPending}>
                  Re-classify from scratch
                </Button>
              </div>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

"use client";

import { formatDistanceToNowStrict } from "date-fns";
import { ExternalLink, Loader2, Quote, RefreshCw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import type { InterviewPrep, Job } from "@/lib/api/client";
import { useGeneratePrep, usePreps } from "@/lib/api/hooks";

import { PracticeNote } from "./practice-note";

const STAR = [
  ["situation", "Situation"],
  ["task", "Task"],
  ["action", "Action"],
  ["result", "Result"],
] as const;

/** company_insights is stored as "[title](url)\nsnippet" blocks separated by blank lines. */
function parseInsights(text: string) {
  return text.split(/\n\n+/).flatMap((block) => {
    const m = block.match(/^\[(.*)\]\((https?:\/\/[^)\s]+)\)\n?([\s\S]*)$/);
    return m ? [{ title: m[1], url: m[2], snippet: m[3] }] : [];
  });
}

function PrepContent({ job, prep }: { job: Job; prep: InterviewPrep }) {
  const qa = prep.questions_and_answers;
  const notes = prep.practice_notes ?? {};
  const insights = prep.company_insights ? parseInsights(prep.company_insights) : [];

  return (
    <div className="flex flex-col gap-6">
      <section>
        <h3 className="mb-2 text-sm font-semibold">
          Behavioral <span className="font-normal text-muted-foreground">· STAR outlines</span>
        </h3>
        <Accordion multiple defaultValue={["b0"]} className="rounded-lg border">
          {qa.behavioral_questions.map((q, i) => (
            <AccordionItem key={i} value={`b${i}`} className="px-3">
              <AccordionTrigger className="text-left">{q.question}</AccordionTrigger>
              <AccordionContent className="flex flex-col gap-3">
                <blockquote className="flex gap-2 rounded-md bg-muted/60 px-3 py-2 text-sm">
                  <Quote className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                  <span>
                    <span className="text-muted-foreground">From your resume: </span>
                    {q.resume_evidence}
                  </span>
                </blockquote>
                <dl className="grid gap-2 sm:grid-cols-2">
                  {STAR.map(([key, label]) => (
                    <div key={key} className="rounded-md border bg-card p-2.5">
                      <dt className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                        {label}
                      </dt>
                      <dd className="text-sm">{q.star[key]}</dd>
                    </div>
                  ))}
                </dl>
                <PracticeNote
                  jobId={job.id}
                  prepId={prep.id}
                  noteKey={`b${i}`}
                  initial={notes[`b${i}`] ?? ""}
                />
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold">Technical</h3>
        <Accordion multiple className="rounded-lg border">
          {qa.technical_questions.map((q, i) => (
            <AccordionItem key={i} value={`t${i}`} className="px-3">
              <AccordionTrigger className="text-left">
                <span className="flex flex-col items-start gap-1">
                  {q.question}
                  <Badge variant="secondary">{q.focus_area}</Badge>
                </span>
              </AccordionTrigger>
              <AccordionContent className="flex flex-col gap-3">
                <div>
                  <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    A strong answer covers
                  </p>
                  <ul className="list-disc space-y-0.5 pl-5 text-sm">
                    {q.answer_guidelines.map((g, j) => (
                      <li key={j}>{g}</li>
                    ))}
                  </ul>
                </div>
                <PracticeNote
                  jobId={job.id}
                  prepId={prep.id}
                  noteKey={`t${i}`}
                  initial={notes[`t${i}`] ?? ""}
                />
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold">Company insights</h3>
        {insights.length ? (
          <ul className="flex flex-col gap-2">
            {insights.map((s) => (
              <li key={s.url} className="rounded-lg border bg-card p-3 text-sm">
                <a
                  href={s.url}
                  target="_blank"
                  rel="noopener noreferrer nofollow"
                  className="flex items-center gap-1 font-medium hover:underline"
                >
                  {s.title || s.url}
                  <ExternalLink className="size-3.5 shrink-0" />
                </a>
                <p className="mt-1 line-clamp-3 text-muted-foreground">{s.snippet}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            No web results. Set TAVILY_API_KEY on the backend to include company research.
          </p>
        )}
      </section>
    </div>
  );
}

export function PrepPanel({ job }: { job: Job }) {
  const { data, isPending } = usePreps(job.id);
  const preps = data ?? [];
  const generate = useGeneratePrep(job.id);
  const [selected, setSelected] = useState<string | null>(null);

  if (isPending) return <Skeleton className="h-48" />;
  const prep = preps.find((p) => p.id === selected) ?? preps[0];

  const generateButton = (
    <Button
      variant={prep ? "outline" : "default"}
      size={prep ? "sm" : "default"}
      disabled={generate.isPending}
      onClick={() => generate.mutate(undefined, { onSuccess: (p) => setSelected(p.id) })}
    >
      {generate.isPending ? (
        <Loader2 className="animate-spin" />
      ) : prep ? (
        <RefreshCw />
      ) : (
        <Sparkles />
      )}
      {generate.isPending ? "Generating…" : prep ? "Regenerate" : "Generate interview prep"}
    </Button>
  );

  return (
    <div className="flex flex-col gap-4">
      {generate.isError && (
        <Alert variant="destructive">
          <AlertTitle>Couldn&apos;t generate prep</AlertTitle>
          <AlertDescription>
            {generate.error.message}
            {/resume/i.test(generate.error.message) && (
              <>
                {" "}
                <Link href="/resume" className="underline">
                  Add your resume
                </Link>
              </>
            )}
          </AlertDescription>
        </Alert>
      )}

      {!prep ? (
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed px-6 py-10 text-center">
          <Sparkles className="size-6 text-muted-foreground" />
          <p className="max-w-sm text-sm text-muted-foreground">
            Behavioral questions mapped to your resume, technical questions for this role, and
            STAR outlines. Generated automatically when an interview invite arrives.
          </p>
          {generateButton}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {preps.length > 1 ? (
              <Select
                items={preps.map((p, i) => ({
                  value: p.id,
                  label: `Version ${preps.length - i}`,
                }))}
                value={prep.id}
                onValueChange={(v) => v && setSelected(v)}
              >
                <SelectTrigger size="sm" aria-label="Prep version">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {preps.map((p, i) => (
                    <SelectItem key={p.id} value={p.id}>
                      Version {preps.length - i}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : null}
            <span>
              Generated {formatDistanceToNowStrict(new Date(prep.created_at), { addSuffix: true })}
              {prep.model === "mock" ? " · mock AI" : prep.model ? ` · ${prep.model}` : ""}
            </span>
            <span className="ml-auto">{generateButton}</span>
          </div>
          <PrepContent key={prep.id} job={job} prep={prep} />
        </>
      )}
    </div>
  );
}

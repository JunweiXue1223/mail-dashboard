"use client";

import { CheckCircle2, FileUp, Loader2 } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useResume, useSaveResume } from "@/lib/api/hooks";

export function ResumeEditor() {
  const { data, isPending } = useResume();
  const save = useSaveResume();
  const fileInput = useRef<HTMLInputElement>(null);
  // null = untouched, so server data shows through until the user types.
  const [draft, setDraft] = useState<string | null>(null);
  const text = draft ?? data?.resume_text ?? "";
  const dirty = draft !== null && draft !== (data?.resume_text ?? "");

  function onSaved(label: string) {
    return {
      onSuccess: () => {
        setDraft(null);
        toast.success(label);
      },
      onError: (e: Error) => toast.error(e.message),
    };
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-5">
      <div>
        <h1 className="text-xl font-semibold">Resume</h1>
        <p className="text-sm text-muted-foreground">
          Interview prep only cites experience that appears word-for-word here, so keep it
          complete and specific.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Resume text</CardTitle>
          <CardDescription>
            Paste it, or upload a PDF / .txt / .md (scanned PDFs have no text to extract).
          </CardDescription>
        </CardHeader>
        <CardContent>
          {isPending ? (
            <Skeleton className="h-96" />
          ) : (
            <Textarea
              value={text}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={"Jane Doe — Software Engineer\n- Built …\n- Led …"}
              className="min-h-96 font-mono text-sm"
              aria-label="Resume text"
            />
          )}
        </CardContent>
        <CardFooter className="flex flex-wrap items-center gap-2">
          <Button
            disabled={!dirty || save.isPending}
            onClick={() => save.mutate({ text }, onSaved("Resume saved"))}
          >
            {save.isPending && <Loader2 className="animate-spin" />}
            Save
          </Button>
          <input
            ref={fileInput}
            type="file"
            accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
            hidden
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) save.mutate({ file }, onSaved(`Imported ${file.name}`));
            }}
          />
          <Button
            variant="outline"
            disabled={save.isPending}
            onClick={() => fileInput.current?.click()}
          >
            <FileUp /> Upload file
          </Button>
          {dirty && (
            <Button variant="ghost" onClick={() => setDraft(null)}>
              Discard changes
            </Button>
          )}
          <span className="ml-auto text-xs text-muted-foreground">
            {data?.resume_text ? (
              <span className="flex items-center gap-1">
                <CheckCircle2 className="size-3.5 text-emerald-600" />
                Saved{data.has_embedding ? " · embedded for matching" : ""}
              </span>
            ) : (
              !isPending && "No resume saved yet"
            )}
          </span>
        </CardFooter>
      </Card>
    </div>
  );
}

"use client";

import { Check, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Textarea } from "@/components/ui/textarea";
import { useSaveNotes } from "@/lib/api/hooks";

const SAVE_DELAY_MS = 800;

/** Autosaving notes field; each keystroke burst becomes one PATCH merging just this key. */
export function PracticeNote({
  jobId,
  prepId,
  noteKey,
  initial,
}: {
  jobId: string;
  prepId: string;
  noteKey: string;
  initial: string;
}) {
  const [text, setText] = useState(initial);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const save = useSaveNotes(jobId);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastSaved = useRef(initial);

  function flush(value: string) {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    if (value === lastSaved.current) return;
    setState("saving");
    save.mutate(
      { prepId, notes: { [noteKey]: value } },
      {
        onSuccess: () => {
          lastSaved.current = value;
          setState("saved");
        },
        onError: () => setState("error"),
      },
    );
  }

  // Save anything still pending when the drawer closes. `unsaved` is written in the
  // change handler (refs must not be written during render).
  const unsaved = useRef(initial);
  useEffect(
    () => () => {
      if (timer.current) flush(unsaved.current);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  return (
    <div className="grid gap-1.5">
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <label htmlFor={`${prepId}-${noteKey}`}>Your practice notes</label>
        <span aria-live="polite" className="flex items-center gap-1">
          {state === "saving" && <Loader2 className="size-3 animate-spin" />}
          {state === "saved" && <Check className="size-3" />}
          {state === "saving" ? "Saving" : state === "saved" ? "Saved" : state === "error" ? "Not saved" : ""}
        </span>
      </div>
      <Textarea
        id={`${prepId}-${noteKey}`}
        value={text}
        placeholder="Draft your answer, numbers to mention, follow-ups to expect…"
        className="min-h-20 bg-background"
        onChange={(e) => {
          const value = e.target.value;
          unsaved.current = value;
          setText(value);
          setState("idle");
          if (timer.current) clearTimeout(timer.current);
          timer.current = setTimeout(() => flush(value), SAVE_DELAY_MS);
        }}
        onBlur={() => flush(text)}
      />
    </div>
  );
}

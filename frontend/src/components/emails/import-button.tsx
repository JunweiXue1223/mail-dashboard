"use client";

import { Upload } from "lucide-react";
import { useRef } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useImportEmails } from "@/lib/api/hooks";

export function ImportEmailsButton() {
  const input = useRef<HTMLInputElement>(null);
  const importer = useImportEmails();

  return (
    <>
      <input
        ref={input}
        type="file"
        accept=".eml,message/rfc822"
        multiple
        hidden
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = "";
          if (!files.length) return;
          importer.mutate(files, {
            onSuccess: (results) => {
              const dupes = results.filter((r) => r.duplicate).length;
              const added = results.length - dupes;
              toast.success(
                `Imported ${added} email${added === 1 ? "" : "s"}` +
                  (dupes ? ` · ${dupes} already imported` : ""),
              );
            },
            onError: (err) => toast.error(`Import failed: ${err.message}`),
          });
        }}
      />
      <Button onClick={() => input.current?.click()} disabled={importer.isPending}>
        <Upload />
        {importer.isPending ? "Importing…" : "Import .eml"}
      </Button>
    </>
  );
}

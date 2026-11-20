"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { JobStatus } from "@/lib/api/client";
import { STATUSES } from "@/lib/labels";
import { cn } from "@/lib/utils";

const ITEMS = STATUSES.map((s) => ({ value: s.value, label: s.label }));

export function StatusSelect({
  value,
  onChange,
  size = "default",
  className,
}: {
  value: JobStatus;
  onChange: (s: JobStatus) => void;
  size?: "sm" | "default";
  className?: string;
}) {
  return (
    <Select
      items={ITEMS}
      value={value}
      onValueChange={(v) => v && v !== value && onChange(v as JobStatus)}
    >
      <SelectTrigger size={size} className={cn("min-w-32", className)} aria-label="Status">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {STATUSES.map((s) => (
          <SelectItem key={s.value} value={s.value}>
            <span className={cn("size-2 rounded-full", s.dot)} />
            {s.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

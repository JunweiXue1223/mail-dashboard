import { Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { EmailCategory, ProcessingStatus } from "@/lib/api/client";
import { category as categoryInfo, PROCESSING } from "@/lib/labels";
import { cn } from "@/lib/utils";

export function CategoryBadge({ category }: { category: EmailCategory }) {
  const info = categoryInfo(category);
  return <Badge className={cn("border-transparent", info.className)}>{info.label}</Badge>;
}

export function ProcessingBadge({ status }: { status: ProcessingStatus }) {
  if (status === "done") return null;
  return (
    <Badge variant={status === "failed" ? "destructive" : "outline"}>
      {status === "pending" && <Loader2 className="animate-spin" />}
      {PROCESSING[status]}
    </Badge>
  );
}

"use client";

import { BriefcaseBusiness, FileText, Inbox, KanbanSquare, LogOut } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useHealth, useSession } from "@/lib/api/hooks";
import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/board", label: "Board", icon: KanbanSquare },
  { href: "/emails", label: "Emails", icon: Inbox },
  { href: "/resume", label: "Resume", icon: FileText },
];

function BackendStatus() {
  const { data, isError, isPending } = useHealth();
  if (isPending) return null;
  if (isError) {
    return (
      <Badge variant="destructive" title="Start the API: cd backend && .venv/bin/uvicorn app.main:app">
        Backend offline
      </Badge>
    );
  }
  return (
    <Tooltip>
      <TooltipTrigger render={<span />}>
        <Badge
          variant="outline"
          className={cn(!data.llm && "border-amber-300 text-amber-700 dark:text-amber-300")}
        >
          {data.llm ? "Gemini" : "Mock AI"}
        </Badge>
      </TooltipTrigger>
      <TooltipContent>
        {data.llm
          ? "Classification and prep use Gemini."
          : "No GEMINI_API_KEY: classification and prep use keyword heuristics."}
      </TooltipContent>
    </Tooltip>
  );
}

function Account() {
  const { data } = useSession();
  if (!data?.authEnabled) return null; // local dev without Google sign-in
  return (
    <form action="/api/auth/logout" method="post">
      <Tooltip>
        <TooltipTrigger
          render={<Button type="submit" variant="ghost" size="icon" aria-label="Sign out" />}
        >
          <LogOut />
        </TooltipTrigger>
        <TooltipContent>Sign out {data.email}</TooltipContent>
      </Tooltip>
    </form>
  );
}

export function AppNav() {
  const pathname = usePathname();
  // Public pages: no app links or session-backed widgets.
  if (pathname.startsWith("/login") || pathname.startsWith("/privacy")) {
    return (
      <header className="border-b bg-background/90">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-2 px-4 font-semibold">
          <BriefcaseBusiness className="size-5" />
          Job Tracker
        </div>
      </header>
    );
  }
  return (
    <header className="sticky top-0 z-30 border-b bg-background/90 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4 sm:gap-6">
        <Link href="/board" className="flex items-center gap-2 font-semibold whitespace-nowrap">
          <BriefcaseBusiness className="size-5" />
          Job Tracker
        </Link>
        <nav className="flex items-center gap-1">
          {LINKS.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground",
                pathname.startsWith(href) && "bg-muted text-foreground",
              )}
            >
              <Icon className="size-4" />
              <span className="hidden sm:inline">{label}</span>
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <BackendStatus />
          <Account />
        </div>
      </div>
    </header>
  );
}

"use client";

import { LogIn } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const ERRORS: Record<string, string> = {
  denied: "That Google account isn't allowed to use this tracker.",
  expired: "The sign-in attempt expired. Please try again.",
  cancelled: "Sign-in was cancelled.",
  failed: "Google sign-in failed. Please try again.",
  unavailable: "Sign-in isn't configured on this deployment.",
};

export function SignInCard() {
  const params = useSearchParams();
  const error = params.get("error");
  const next = params.get("next") ?? "/board";
  return (
    <Card className="w-full max-w-sm">
      <CardHeader>
        <CardTitle>Sign in</CardTitle>
        <CardDescription>
          This tracker holds data from your inbox, so it&apos;s limited to approved Google
          accounts.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{ERRORS[error] ?? ERRORS.failed}</AlertDescription>
          </Alert>
        )}
        {/* A plain link: sign-in is a Route Handler redirect, not a client navigation. */}
        <a
          href={`/api/auth/login?next=${encodeURIComponent(next)}`}
          className={buttonVariants({ className: "w-full" })}
        >
          <LogIn />
          Continue with Google
        </a>
        <p className="text-center text-xs text-muted-foreground">
          <Link href="/privacy" className="underline underline-offset-4">
            Privacy policy
          </Link>
        </p>
      </CardContent>
    </Card>
  );
}

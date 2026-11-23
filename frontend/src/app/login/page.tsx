import { Suspense } from "react";

import { SignInCard } from "./sign-in-card";

export const metadata = { title: "Sign in · Job Tracker" };

export default function LoginPage() {
  // SignInCard reads ?next= and ?error=, which needs a Suspense boundary to prerender.
  return (
    <div className="flex flex-1 items-center justify-center py-16">
      <Suspense>
        <SignInCard />
      </Suspense>
    </div>
  );
}

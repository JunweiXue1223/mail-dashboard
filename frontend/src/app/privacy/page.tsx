import Link from "next/link";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata = { title: "Privacy · Job Tracker" };

// Public (see proxy.ts matcher): Google's OAuth consent screen links here.
export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-2xl py-8">
      <Card>
        <CardHeader>
          <CardTitle>Privacy policy</CardTitle>
          <CardDescription>Job Tracker · last updated 30 November 2026</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5 text-sm leading-relaxed">
          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">What this app is</h2>
            <p>
              Job Tracker is a personal tool run by its owner for their own job search. It is not
              a public service: sign-in is limited to an allow-list of Google accounts, and no one
              else can create an account.
            </p>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">Google data it accesses</h2>
            <ul className="list-disc space-y-1 pl-5">
              <li>
                <strong>Sign-in</strong> uses the <code>openid</code> and <code>email</code>{" "}
                scopes, only to check that the signed-in account is on the allow-list.
              </li>
              <li>
                <strong>Gmail</strong> is accessed with the read-only scope (
                <code>gmail.readonly</code>) for the owner&apos;s own mailbox. The app never
                sends, deletes, labels or modifies email.
              </li>
            </ul>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">How the data is used</h2>
            <p>
              New messages are fetched periodically. Each message is cleaned (long digit runs such
              as verification codes are masked, and the body is truncated) and sent to Google&apos;s
              Gemini API to decide whether it is about a job application and, if so, the employer,
              role and stage. Results are shown on a private job board. When an application
              reaches the interview stage, the owner&apos;s resume and public web search results
              are used to draft interview preparation notes.
            </p>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">Where it is stored</h2>
            <p>
              Cleaned email text, extracted job details and interview notes are stored in a
              private Postgres database (Neon, Sydney region). The Gmail authorization token is
              kept in Google Cloud Secret Manager. Data is not sold, shared with third parties or
              used for advertising, and it is not used to train any model by this app.
            </p>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">Google API Services User Data Policy</h2>
            <p>
              Use of information received from Google APIs adheres to the{" "}
              <a
                href="https://developers.google.com/terms/api-services-user-data-policy"
                className="underline underline-offset-4"
                target="_blank"
                rel="noreferrer"
              >
                Google API Services User Data Policy
              </a>
              , including the Limited Use requirements.
            </p>
          </section>

          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">Revoking access and deleting data</h2>
            <p>
              Gmail access can be revoked at any time from{" "}
              <a
                href="https://myaccount.google.com/permissions"
                className="underline underline-offset-4"
                target="_blank"
                rel="noreferrer"
              >
                your Google Account permissions
              </a>
              . The owner can delete the stored data by deleting the database.
            </p>
          </section>

          <p className="text-muted-foreground">
            <Link href="/login" className="underline underline-offset-4">
              Back to sign in
            </Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}

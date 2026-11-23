import { Suspense } from "react";

import { EmailsView } from "./emails-view";

export const metadata = { title: "Emails · Job Tracker" };

export default function EmailsPage() {
  return (
    <Suspense>
      <EmailsView />
    </Suspense>
  );
}

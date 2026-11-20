import { type NextRequest, NextResponse } from "next/server";

import { viewer } from "@/lib/auth/request";

/** Who is signed in, for the nav. `authEnabled: false` means local dev without Google settings. */
export async function GET(request: NextRequest) {
  const v = await viewer(request);
  if (!v.ok) return NextResponse.json({ detail: v.reason }, { status: v.status });
  return NextResponse.json(
    { email: v.email, authEnabled: v.email !== null },
    { headers: { "Cache-Control": "no-store" } },
  );
}

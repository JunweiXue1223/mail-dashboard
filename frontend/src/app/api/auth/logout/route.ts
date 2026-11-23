import { type NextRequest, NextResponse } from "next/server";

import { appOrigin } from "@/lib/auth/request";
import { SESSION_COOKIE } from "@/lib/auth/session";

/** POST only, so a link or image on another site can't sign you out. */
export async function POST(request: NextRequest) {
  const response = NextResponse.redirect(new URL("/login", appOrigin(request)), 303);
  response.cookies.delete(SESSION_COOKIE);
  return response;
}

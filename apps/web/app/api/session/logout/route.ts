import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { backendUrl } from "../../../../lib/server/backend";
import {
  clearSessionCookies,
  SESSION_COOKIE,
} from "../../../../lib/server/session";

export async function POST(request: NextRequest): Promise<Response> {
  const accessToken = request.cookies.get(SESSION_COOKIE)?.value;
  if (accessToken !== undefined) {
    try {
      await fetch(backendUrl("auth/logout"), {
        cache: "no-store",
        headers: { Authorization: `Bearer ${accessToken}` },
        method: "POST",
      });
    } catch {
      // Clear the browser session even when the backend cannot be reached.
    }
  }

  const response = new NextResponse(null, { status: 204 });
  clearSessionCookies(response);
  return response;
}

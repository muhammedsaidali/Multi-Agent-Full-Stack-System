import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { backendUrl } from "../../../../lib/server/backend";
import {
  clearSessionCookies,
  isBackendSession,
  SESSION_COOKIE,
  SESSION_REFRESH_COOKIE,
} from "../../../../lib/server/session";

export async function POST(request: NextRequest): Promise<Response> {
  const accessToken = request.cookies.get(SESSION_COOKIE)?.value;
  const refreshToken = request.cookies.get(SESSION_REFRESH_COOKIE)?.value;
  let tokenToRevoke = accessToken;
  if (refreshToken !== undefined) {
    try {
      const refreshed = await fetch(backendUrl("auth/refresh"), {
        body: JSON.stringify({ refresh_token: refreshToken }),
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        method: "POST",
      });
      const payload: unknown = await refreshed.json();
      if (refreshed.ok && isBackendSession(payload)) {
        tokenToRevoke = payload.access_token;
      }
    } catch {
      // Clear the browser session even when the backend cannot be reached.
    }
  }
  if (tokenToRevoke !== undefined) {
    try {
      await fetch(backendUrl("auth/logout"), {
        cache: "no-store",
        headers: { Authorization: `Bearer ${tokenToRevoke}` },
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

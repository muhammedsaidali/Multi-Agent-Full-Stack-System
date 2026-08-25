import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { backendUrl, safeApiError } from "../../../lib/server/backend";
import {
  isBackendSession,
  publicSession,
  setSessionCookies,
} from "../../../lib/server/session";

export async function createSession(
  request: NextRequest,
  endpoint: "login" | "register",
): Promise<Response> {
  let upstream: Response;
  try {
    upstream = await fetch(backendUrl(`auth/${endpoint}`), {
      body: await request.text(),
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      method: "POST",
    });
  } catch {
    return safeApiError(502, "The authentication service is unavailable");
  }
  const payload: unknown = await upstream.json();
  if (!upstream.ok) {
    return NextResponse.json(payload, { status: upstream.status });
  }
  if (!isBackendSession(payload)) {
    return safeApiError(502, "The authentication service returned an invalid response");
  }

  const response = NextResponse.json(publicSession(payload), { status: upstream.status });
  setSessionCookies(response, payload);
  return response;
}

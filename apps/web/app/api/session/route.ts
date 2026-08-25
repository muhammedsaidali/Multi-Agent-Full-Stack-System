import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { safeApiError } from "../../../lib/server/backend";
import {
  decodePublicSession,
  SESSION_PROFILE_COOKIE,
} from "../../../lib/server/session";

export function GET(request: NextRequest): Response {
  const session = decodePublicSession(request.cookies.get(SESSION_PROFILE_COOKIE)?.value);
  if (session === undefined) {
    return safeApiError(401, "Authentication is required");
  }
  return NextResponse.json(session);
}

import type { NextRequest } from "next/server";

import { createSession } from "../_shared";

export function POST(request: NextRequest): Promise<Response> {
  return createSession(request, "register");
}

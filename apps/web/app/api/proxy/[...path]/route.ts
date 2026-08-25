import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { backendUrl, safeApiError } from "../../../../lib/server/backend";
import {
  clearSessionCookies,
  SESSION_COOKIE,
} from "../../../../lib/server/session";

type RouteContext = Readonly<{ params: Promise<{ path: string[] }> }>;

async function proxy(request: NextRequest, context: RouteContext): Promise<Response> {
  const accessToken = request.cookies.get(SESSION_COOKIE)?.value;
  if (accessToken === undefined) {
    return safeApiError(401, "Authentication is required");
  }

  const { path } = await context.params;
  const url = backendUrl(path.join("/"));
  url.search = request.nextUrl.search;
  const headers = new Headers({
    Accept: request.headers.get("Accept") ?? "application/json",
    Authorization: `Bearer ${accessToken}`,
  });
  const contentType = request.headers.get("Content-Type");
  if (contentType !== null) {
    headers.set("Content-Type", contentType);
  }

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  const upstream = await fetch(url, {
    body: hasBody ? await request.arrayBuffer() : null,
    cache: "no-store",
    headers,
    method: request.method,
    signal: request.signal,
  });
  const responseHeaders = new Headers();
  for (const name of ["Cache-Control", "Content-Disposition", "Content-Type", "WWW-Authenticate"]) {
    const value = upstream.headers.get(name);
    if (value !== null) {
      responseHeaders.set(name, value);
    }
  }
  const response = new NextResponse(upstream.status === 204 ? null : upstream.body, {
    headers: responseHeaders,
    status: upstream.status,
  });
  if (upstream.status === 401) {
    clearSessionCookies(response);
  }
  return response;
}

export function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  return proxy(request, context);
}

export function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  return proxy(request, context);
}

export function DELETE(request: NextRequest, context: RouteContext): Promise<Response> {
  return proxy(request, context);
}

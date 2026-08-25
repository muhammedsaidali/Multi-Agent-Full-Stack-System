import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { backendUrl, safeApiError } from "../../../../lib/server/backend";
import {
  type BackendSession,
  clearSessionCookies,
  isBackendSession,
  SESSION_COOKIE,
  SESSION_REFRESH_COOKIE,
  setSessionCookies,
} from "../../../../lib/server/session";

type RouteContext = Readonly<{ params: Promise<{ path: string[] }> }>;

async function proxy(request: NextRequest, context: RouteContext): Promise<Response> {
  let accessToken = request.cookies.get(SESSION_COOKIE)?.value;
  const refreshToken = request.cookies.get(SESSION_REFRESH_COOKIE)?.value;
  if (accessToken === undefined && refreshToken === undefined) {
    return safeApiError(401, "Authentication is required");
  }

  const { path } = await context.params;
  const url = backendUrl(path.join("/"));
  url.search = request.nextUrl.search;
  const headers = new Headers({ Accept: request.headers.get("Accept") ?? "application/json" });
  const contentType = request.headers.get("Content-Type");
  if (contentType !== null) {
    headers.set("Content-Type", contentType);
  }

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  const body = hasBody ? await request.arrayBuffer() : null;
  const callBackend = (token: string): Promise<Response> => {
    headers.set("Authorization", `Bearer ${token}`);
    return fetch(url, {
      body: body?.slice(0) ?? null,
      cache: "no-store",
      headers,
      method: request.method,
      signal: request.signal,
    });
  };

  let upstream = accessToken === undefined ? undefined : await callBackend(accessToken);
  let rotatedSession: BackendSession | undefined;
  if ((upstream === undefined || upstream.status === 401) && refreshToken !== undefined) {
    await upstream?.body?.cancel();
    const refreshed = await fetch(backendUrl("auth/refresh"), {
      body: JSON.stringify({ refresh_token: refreshToken }),
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      method: "POST",
      signal: request.signal,
    });
    const payload: unknown = await refreshed.json();
    if (refreshed.ok && isBackendSession(payload)) {
      rotatedSession = payload;
      accessToken = payload.access_token;
      upstream = await callBackend(accessToken);
    }
  }
  if (upstream === undefined) {
    const response = safeApiError(401, "Authentication is required");
    clearSessionCookies(response);
    return response;
  }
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
  } else if (rotatedSession !== undefined) {
    setSessionCookies(response, rotatedSession);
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

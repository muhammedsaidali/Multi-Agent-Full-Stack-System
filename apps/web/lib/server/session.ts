import type { NextResponse } from "next/server";

import type { Session, User } from "../../types/api";

export const SESSION_COOKIE = "lattice_session";
export const SESSION_REFRESH_COOKIE = "lattice_session_refresh";
export const SESSION_PROFILE_COOKIE = "lattice_session_profile";

export type BackendSession = Session &
  Readonly<{
    access_token: string;
    refresh_expires_at: string;
    refresh_token: string;
    token_type: "bearer";
  }>;

function cookieOptions(expires: Date) {
  return {
    expires,
    httpOnly: true,
    path: "/",
    sameSite: "lax" as const,
    secure:
      process.env.NODE_ENV === "production" && process.env.SESSION_COOKIE_SECURE !== "false",
  };
}

export function isBackendSession(value: unknown): value is BackendSession {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Partial<BackendSession>;
  return (
    typeof candidate.access_token === "string" &&
    typeof candidate.refresh_token === "string" &&
    typeof candidate.refresh_expires_at === "string" &&
    candidate.token_type === "bearer" &&
    typeof candidate.expires_at === "string" &&
    isUser(candidate.user)
  );
}

function isUser(value: unknown): value is User {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Partial<User>;
  return (
    typeof candidate.id === "string" &&
    typeof candidate.email === "string" &&
    typeof candidate.display_name === "string" &&
    typeof candidate.is_active === "boolean" &&
    typeof candidate.created_at === "string"
  );
}

export function publicSession(session: BackendSession): Session {
  return { expires_at: session.refresh_expires_at, user: session.user };
}

export function setSessionCookies(response: NextResponse, session: BackendSession): void {
  const accessExpires = new Date(session.expires_at);
  const refreshExpires = new Date(session.refresh_expires_at);
  response.cookies.set(SESSION_COOKIE, session.access_token, cookieOptions(accessExpires));
  response.cookies.set(
    SESSION_REFRESH_COOKIE,
    session.refresh_token,
    cookieOptions(refreshExpires),
  );
  response.cookies.set(
    SESSION_PROFILE_COOKIE,
    Buffer.from(JSON.stringify(publicSession(session)), "utf8").toString("base64url"),
    cookieOptions(refreshExpires),
  );
}

export function clearSessionCookies(response: NextResponse): void {
  response.cookies.delete(SESSION_COOKIE);
  response.cookies.delete(SESSION_REFRESH_COOKIE);
  response.cookies.delete(SESSION_PROFILE_COOKIE);
}

export function decodePublicSession(encoded: string | undefined): Session | undefined {
  if (encoded === undefined) {
    return undefined;
  }
  try {
    const value: unknown = JSON.parse(Buffer.from(encoded, "base64url").toString("utf8"));
    if (typeof value !== "object" || value === null) {
      return undefined;
    }
    const candidate = value as Partial<Session>;
    if (typeof candidate.expires_at !== "string" || !isUser(candidate.user)) {
      return undefined;
    }
    if (new Date(candidate.expires_at).getTime() <= Date.now()) {
      return undefined;
    }
    return { expires_at: candidate.expires_at, user: candidate.user };
  } catch {
    return undefined;
  }
}

import { apiRequest } from "../lib/api-client";
import type { Session } from "../types/api";

const SESSION_API_BASE_URL = "/api";

export function getSession(): Promise<Session> {
  return apiRequest<Session>("session", { baseUrl: SESSION_API_BASE_URL });
}

export function login(credentials: Readonly<{ email: string; password: string }>): Promise<Session> {
  return apiRequest<Session>("session/login", {
    baseUrl: SESSION_API_BASE_URL,
    body: JSON.stringify(credentials),
    method: "POST",
  });
}

export function register(
  details: Readonly<{ display_name: string; email: string; password: string }>,
): Promise<Session> {
  return apiRequest<Session>("session/register", {
    baseUrl: SESSION_API_BASE_URL,
    body: JSON.stringify(details),
    method: "POST",
  });
}

export function logout(): Promise<undefined> {
  return apiRequest<undefined>("session/logout", {
    baseUrl: SESSION_API_BASE_URL,
    method: "POST",
  });
}

import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "./route";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("login session route", () => {
  it("keeps the FastAPI bearer token in HttpOnly cookies", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(
        Response.json({
          access_token: "private-token",
          expires_at: "2030-01-01T00:00:00Z",
          refresh_expires_at: "2030-02-01T00:00:00Z",
          refresh_token: "private-refresh-token",
          token_type: "bearer",
          user: {
            created_at: "2026-01-01T00:00:00Z",
            display_name: "Ada Lovelace",
            email: "ada@example.com",
            id: "user-1",
            is_active: true,
          },
        }),
      ),
    );
    const request = new NextRequest("http://localhost/api/session/login", {
      body: JSON.stringify({ email: "ada@example.com", password: "password" }),
      headers: { "Content-Type": "application/json" },
      method: "POST",
    });

    const response = await POST(request);
    const payload: unknown = await response.json();
    const cookies = response.headers.get("set-cookie") ?? "";

    expect(payload).toEqual({
      expires_at: "2030-02-01T00:00:00Z",
      user: {
        created_at: "2026-01-01T00:00:00Z",
        display_name: "Ada Lovelace",
        email: "ada@example.com",
        id: "user-1",
        is_active: true,
      },
    });
    expect(JSON.stringify(payload)).not.toContain("private-token");
    expect(JSON.stringify(payload)).not.toContain("private-refresh-token");
    expect(cookies).toContain("lattice_session=private-token");
    expect(cookies).toContain("lattice_session_refresh=private-refresh-token");
    expect(cookies).toContain("HttpOnly");
  });
});

import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "./route";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("logout session route", () => {
  it("rotates then revokes the refresh-backed session before clearing cookies", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        Response.json({
          access_token: "final-access",
          expires_at: "2030-01-01T00:15:00Z",
          refresh_expires_at: "2030-02-01T00:00:00Z",
          refresh_token: "final-refresh",
          token_type: "bearer",
          user: {
            created_at: "2026-01-01T00:00:00Z",
            display_name: "Ada Lovelace",
            email: "ada@example.com",
            id: "user-1",
            is_active: true,
          },
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://localhost/api/session/logout", {
      headers: {
        Cookie: "lattice_session=old-access; lattice_session_refresh=valid-refresh",
      },
      method: "POST",
    });

    const response = await POST(request);

    expect(response.status).toBe(204);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe(
      JSON.stringify({ refresh_token: "valid-refresh" }),
    );
    expect(new Headers(fetchMock.mock.calls[1]?.[1]?.headers).get("Authorization")).toBe(
      "Bearer final-access",
    );
    const cookies = response.headers.get("set-cookie") ?? "";
    expect(cookies).toContain("lattice_session=");
    expect(cookies).toContain("lattice_session_refresh=");
    expect(cookies).toContain("Expires=Thu, 01 Jan 1970 00:00:00 GMT");
  });
});

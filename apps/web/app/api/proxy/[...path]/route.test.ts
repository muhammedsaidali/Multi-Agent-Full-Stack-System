import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GET } from "./route";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("authenticated API proxy", () => {
  it("injects the HttpOnly session token without exposing it to client code", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      Response.json({ items: [], total: 0 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://localhost/api/proxy/workspaces?limit=10", {
      headers: { Cookie: "lattice_session=private-token" },
    });

    const response = await GET(request, {
      params: Promise.resolve({ path: ["workspaces"] }),
    });

    expect(response.status).toBe(200);
    const [target, options] = fetchMock.mock.calls[0] ?? [];
    expect(target).toBeInstanceOf(URL);
    if (!(target instanceof URL)) {
      throw new TypeError("Expected the proxy to call the backend with a URL");
    }
    expect(target.href).toBe("http://127.0.0.1:8000/v1/workspaces?limit=10");
    expect(new Headers(options?.headers).get("Authorization")).toBe(
      "Bearer private-token",
    );
  });

  it("rejects unauthenticated requests before contacting FastAPI", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://localhost/api/proxy/workspaces");

    const response = await GET(request, {
      params: Promise.resolve({ path: ["workspaces"] }),
    });

    expect(response.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rotates an expired access session server-side and retries once", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ error: "expired" }, { status: 401 }))
      .mockResolvedValueOnce(
        Response.json({
          access_token: "rotated-access",
          expires_at: "2030-01-01T00:15:00Z",
          refresh_expires_at: "2030-02-01T00:00:00Z",
          refresh_token: "rotated-refresh",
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
      .mockResolvedValueOnce(Response.json({ items: [], total: 0 }));
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest("http://localhost/api/proxy/workspaces", {
      headers: {
        Cookie: "lattice_session=expired-access; lattice_session_refresh=valid-refresh",
      },
    });

    const response = await GET(request, {
      params: Promise.resolve({ path: ["workspaces"] }),
    });

    expect(response.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1]?.[0]).toEqual(
      new URL("http://127.0.0.1:8000/v1/auth/refresh"),
    );
    expect(fetchMock.mock.calls[1]?.[1]?.body).toBe(
      JSON.stringify({ refresh_token: "valid-refresh" }),
    );
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get("Authorization")).toBe(
      "Bearer rotated-access",
    );
    const cookies = response.headers.get("set-cookie") ?? "";
    expect(cookies).toContain("lattice_session=rotated-access");
    expect(cookies).toContain("lattice_session_refresh=rotated-refresh");
  });
});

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
});

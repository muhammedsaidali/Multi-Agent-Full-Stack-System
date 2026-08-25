import { afterEach, describe, expect, it, vi } from "vitest";

import { apiRequest } from "./api-client";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("apiRequest", () => {
  it("sends authenticated JSON requests to the versioned API", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ id: "workspace-1" }), {
        headers: { "Content-Type": "application/json" },
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const response = await apiRequest<{ id: string }>("workspaces", {
      accessToken: "token",
      body: JSON.stringify({ name: "Research" }),
      method: "POST",
    });

    expect(response).toEqual({ id: "workspace-1" });
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, request] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/proxy/workspaces");
    expect(new Headers(request?.headers).get("Authorization")).toBe("Bearer token");
    expect(request?.credentials).toBe("include");
  });

  it("maps the stable backend error envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "forbidden",
              issues: [],
              message: "Access to this workspace is forbidden",
            },
          }),
          {
            headers: { "Content-Type": "application/json" },
            status: 403,
          },
        ),
      ),
    );

    const request = apiRequest("workspaces/private");

    await expect(request).rejects.toMatchObject({
      code: "forbidden",
      message: "Access to this workspace is forbidden",
      status: 403,
    });
  });
});

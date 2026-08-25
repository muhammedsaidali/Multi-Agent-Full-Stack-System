const DEFAULT_API_ORIGIN = "http://127.0.0.1:8000";

export function backendUrl(path: string): URL {
  const origin = process.env.API_ORIGIN ?? DEFAULT_API_ORIGIN;
  return new URL(`/v1/${path.replace(/^\//u, "")}`, origin);
}

export function safeApiError(status: number, message: string): Response {
  return Response.json(
    {
      error: {
        code: status === 401 ? "unauthorized" : "http_error",
        issues: [],
        message,
      },
    },
    { status },
  );
}

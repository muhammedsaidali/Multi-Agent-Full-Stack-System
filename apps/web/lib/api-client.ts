const DEFAULT_API_BASE_URL = "/api/proxy";

export type ApiErrorCode =
  | "request_validation_error"
  | "not_found"
  | "conflict"
  | "forbidden"
  | "unauthorized"
  | "http_error"
  | "internal_error";

export type ValidationIssue = Readonly<{
  location: readonly (string | number)[];
  message: string;
  error_type: string;
}>;

type ApiErrorEnvelope = Readonly<{
  error: Readonly<{
    code: ApiErrorCode;
    message: string;
    issues: readonly ValidationIssue[];
  }>;
}>;

export class ApiRequestError extends Error {
  public readonly code: ApiErrorCode;
  public readonly issues: readonly ValidationIssue[];
  public readonly status: number;

  public constructor(
    message: string,
    options: Readonly<{
      code: ApiErrorCode;
      issues?: readonly ValidationIssue[];
      status: number;
    }>,
  ) {
    super(message);
    this.name = "ApiRequestError";
    this.code = options.code;
    this.issues = options.issues ?? [];
    this.status = options.status;
  }
}

export type ApiRequestOptions = Omit<RequestInit, "headers"> &
  Readonly<{
    accessToken?: string;
    baseUrl?: string;
    headers?: HeadersInit;
  }>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isApiErrorCode(value: unknown): value is ApiErrorCode {
  return (
    value === "request_validation_error" ||
    value === "not_found" ||
    value === "conflict" ||
    value === "forbidden" ||
    value === "unauthorized" ||
    value === "http_error" ||
    value === "internal_error"
  );
}

function readErrorEnvelope(value: unknown): ApiErrorEnvelope | undefined {
  if (!isRecord(value) || !isRecord(value.error)) {
    return undefined;
  }

  const { code, issues, message } = value.error;
  if (!isApiErrorCode(code) || typeof message !== "string" || !Array.isArray(issues)) {
    return undefined;
  }

  return {
    error: {
      code,
      issues: issues.filter((issue): issue is ValidationIssue => {
        if (!isRecord(issue)) {
          return false;
        }
        return (
          Array.isArray(issue.location) &&
          typeof issue.message === "string" &&
          typeof issue.error_type === "string"
        );
      }),
      message,
    },
  };
}

function resolveApiUrl(path: string, overrideBaseUrl?: string): string {
  const baseUrl =
    overrideBaseUrl ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? DEFAULT_API_BASE_URL;
  return `${baseUrl.replace(/\/$/u, "")}/${path.replace(/^\//u, "")}`;
}

async function readJson(response: Response): Promise<unknown> {
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    return undefined;
  }
  return response.json() as Promise<unknown>;
}

export async function apiRequest<TResponse>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<TResponse> {
  const { accessToken, baseUrl, headers: inputHeaders, ...requestOptions } = options;
  const headers = new Headers(inputHeaders);
  headers.set("Accept", "application/json");

  if (accessToken !== undefined) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  if (requestOptions.body !== undefined && !(requestOptions.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(resolveApiUrl(path, baseUrl), {
    ...requestOptions,
    credentials: requestOptions.credentials ?? "include",
    headers,
  });

  if (response.status === 204) {
    return undefined as TResponse;
  }

  const payload = await readJson(response);
  if (!response.ok) {
    const envelope = readErrorEnvelope(payload);
    throw new ApiRequestError(
      envelope?.error.message ?? "The request could not be completed",
      {
        code: envelope?.error.code ?? "http_error",
        issues: envelope?.error.issues ?? [],
        status: response.status,
      },
    );
  }

  return payload as TResponse;
}

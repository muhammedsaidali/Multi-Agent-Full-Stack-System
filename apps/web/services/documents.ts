import { ApiRequestError, apiRequest } from "../lib/api-client";
import type {
  DocumentList,
  DocumentSubmission,
  IngestionJob,
  VisualPreview,
} from "../types/api";

export function listDocuments(workspaceId: string): Promise<DocumentList> {
  return apiRequest<DocumentList>(`documents?workspace_id=${encodeURIComponent(workspaceId)}`);
}

export function deleteDocument(workspaceId: string, documentId: string): Promise<undefined> {
  return apiRequest<undefined>(
    `documents/${encodeURIComponent(documentId)}?workspace_id=${encodeURIComponent(workspaceId)}`,
    { method: "DELETE" },
  );
}

export function reindexDocument(
  workspaceId: string,
  documentId: string,
): Promise<DocumentSubmission> {
  return apiRequest<DocumentSubmission>(
    `documents/${encodeURIComponent(documentId)}/reindex?workspace_id=${encodeURIComponent(workspaceId)}`,
    { method: "POST" },
  );
}

export function getIngestionJob(workspaceId: string, jobId: string): Promise<IngestionJob> {
  return apiRequest<IngestionJob>(
    `ingestion-jobs/${encodeURIComponent(jobId)}?workspace_id=${encodeURIComponent(workspaceId)}`,
  );
}

export function cancelIngestionJob(
  workspaceId: string,
  jobId: string,
): Promise<Readonly<{ cancelled: boolean; job: IngestionJob; queue_signalled: boolean }>> {
  return apiRequest(
    `ingestion-jobs/${encodeURIComponent(jobId)}/cancel?workspace_id=${encodeURIComponent(workspaceId)}`,
    { method: "POST" },
  );
}

export function getVisualPreview(
  workspaceId: string,
  visualAssetId: string,
): Promise<VisualPreview> {
  return apiRequest(
    `documents/visual-assets/${encodeURIComponent(visualAssetId)}/preview?workspace_id=${encodeURIComponent(workspaceId)}`,
  );
}

export function uploadDocument(
  details: Readonly<{
    file: File;
    onProgress: (percent: number) => void;
    title: string;
    workspaceId: string;
  }>,
): Promise<DocumentSubmission> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api/proxy/documents/upload");
    request.responseType = "json";
    request.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) {
        details.onProgress(Math.round((event.loaded / event.total) * 100));
      }
    });
    request.addEventListener("load", () => {
      if (request.status >= 200 && request.status < 300) {
        resolve(request.response as DocumentSubmission);
        return;
      }
      const response = request.response as
        | Readonly<{ error?: Readonly<{ code?: string; message?: string }> }>
        | null;
      reject(
        new ApiRequestError(response?.error?.message ?? "The document could not be uploaded", {
          code: "http_error",
          status: request.status,
        }),
      );
    });
    request.addEventListener("error", () => {
      reject(
        new ApiRequestError("The upload connection was interrupted", {
          code: "http_error",
          status: 0,
        }),
      );
    });

    const body = new FormData();
    body.set("workspace_id", details.workspaceId);
    body.set("title", details.title);
    body.set("file", details.file);
    request.send(body);
  });
}

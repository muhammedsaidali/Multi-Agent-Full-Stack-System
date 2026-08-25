"use client";

import { useEffect, useState } from "react";
import type { SyntheticEvent } from "react";

import { ApiRequestError } from "../lib/api-client";
import {
  cancelIngestionJob,
  deleteDocument,
  getIngestionJob,
  listDocuments,
  reindexDocument,
  uploadDocument,
} from "../services/documents";
import type {
  DocumentRecord,
  IngestionJob,
  Workspace,
} from "../types/api";
import { Button } from "./ui/button";

type PendingJob = Readonly<{ documentId: string; jobId: string }>;

export function DocumentLibrary({
  onSourceSelectionChange,
  workspace,
}: Readonly<{
  onSourceSelectionChange?: (documentIds: readonly string[]) => void;
  workspace: Workspace;
}>) {
  const [documents, setDocuments] = useState<readonly DocumentRecord[]>([]);
  const [selectedSources, setSelectedSources] = useState<readonly string[]>([]);
  const [previewId, setPreviewId] = useState<string | undefined>();
  const [deleteConfirmation, setDeleteConfirmation] = useState<string | undefined>();
  const [pendingJobs, setPendingJobs] = useState<readonly PendingJob[]>([]);
  const [jobStates, setJobStates] = useState<Readonly<Record<string, IngestionJob>>>({});
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [error, setError] = useState<string | undefined>();
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    onSourceSelectionChange?.(selectedSources);
  }, [onSourceSelectionChange, selectedSources]);

  useEffect(() => {
    let active = true;
    void listDocuments(workspace.id)
      .then((response) => {
        if (active) {
          setDocuments(response.items);
          setSelectedSources((current) =>
            current.filter((id) => response.items.some((document) => document.id === id)),
          );
        }
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(errorMessage(caught, "Documents could not be loaded."));
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [reloadKey, workspace.id]);

  useEffect(() => {
    if (pendingJobs.length === 0) {
      return undefined;
    }
    let active = true;
    async function poll(): Promise<void> {
      const results = await Promise.all(
        pendingJobs.map(async (pending) => ({
          job: await getIngestionJob(workspace.id, pending.jobId),
          pending,
        })),
      );
      if (!active) {
        return;
      }
      setJobStates((current) => {
        const next = { ...current };
        for (const { job, pending } of results) {
          next[pending.documentId] = job;
        }
        return next;
      });
      const terminalIds = new Set(
        results
          .filter(({ job }) => isTerminal(job))
          .map(({ pending }) => pending.jobId),
      );
      if (terminalIds.size > 0) {
        setPendingJobs((current) => current.filter((job) => !terminalIds.has(job.jobId)));
        setReloadKey((current) => current + 1);
      }
    }
    void poll().catch((caught: unknown) => {
      if (active) {
        setError(errorMessage(caught, "Ingestion progress could not be refreshed."));
      }
    });
    const timer = window.setInterval(() => {
      void poll().catch((caught: unknown) => {
        if (active) {
          setError(errorMessage(caught, "Ingestion progress could not be refreshed."));
        }
      });
    }, 1500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [pendingJobs, workspace.id]);

  async function handleUpload(
    event: SyntheticEvent<HTMLFormElement, SubmitEvent>,
  ): Promise<void> {
    event.preventDefault();
    const form = event.currentTarget;
    const titleControl = form.elements.namedItem("documentTitle");
    const fileControl = form.elements.namedItem("documentFile");
    const titleValue =
      titleControl instanceof HTMLInputElement ? titleControl.value.trim() : "";
    const fileValue =
      fileControl instanceof HTMLInputElement ? fileControl.files?.item(0) : undefined;
    if (titleValue.length === 0 || fileValue === null || fileValue === undefined) {
      setError("Choose a file and enter a document title.");
      return;
    }
    setUploading(true);
    setUploadProgress(0);
    setError(undefined);
    try {
      const submission = await uploadDocument({
        file: fileValue,
        onProgress: setUploadProgress,
        title: titleValue,
        workspaceId: workspace.id,
      });
      setPendingJobs((current) => [
        ...current.filter((job) => job.documentId !== submission.document_id),
        { documentId: submission.document_id, jobId: submission.job_id },
      ]);
      setReloadKey((current) => current + 1);
      form.reset();
    } catch (caught) {
      setError(errorMessage(caught, "The document could not be uploaded."));
    } finally {
      setUploading(false);
    }
  }

  async function handleReindex(document: DocumentRecord): Promise<void> {
    setError(undefined);
    try {
      const submission = await reindexDocument(workspace.id, document.id);
      setPendingJobs((current) => [
        ...current.filter((job) => job.documentId !== document.id),
        { documentId: document.id, jobId: submission.job_id },
      ]);
    } catch (caught) {
      setError(errorMessage(caught, "Reindexing could not be started."));
    }
  }

  async function handleDelete(documentId: string): Promise<void> {
    setError(undefined);
    try {
      await deleteDocument(workspace.id, documentId);
      setDocuments((current) => current.filter((document) => document.id !== documentId));
      setSelectedSources((current) => current.filter((id) => id !== documentId));
      setDeleteConfirmation(undefined);
      setPreviewId((current) => (current === documentId ? undefined : current));
    } catch (caught) {
      setError(errorMessage(caught, "The document could not be deleted."));
    }
  }

  async function handleCancel(documentId: string, jobId: string): Promise<void> {
    try {
      const response = await cancelIngestionJob(workspace.id, jobId);
      setJobStates((current) => ({ ...current, [documentId]: response.job }));
      setPendingJobs((current) => current.filter((job) => job.jobId !== jobId));
    } catch (caught) {
      setError(errorMessage(caught, "The ingestion job could not be cancelled."));
    }
  }

  function toggleSource(documentId: string): void {
    setSelectedSources((current) =>
      current.includes(documentId)
        ? current.filter((id) => id !== documentId)
        : [...current, documentId],
    );
  }

  const preview = documents.find((document) => document.id === previewId);

  return (
    <section className="document-panel" aria-labelledby="document-heading">
      <div className="document-toolbar">
        <div>
          <p className="eyebrow">{workspace.name}</p>
          <h2 id="document-heading">Document library</h2>
          <p>Upload PDFs and images, follow processing, and choose sources for grounded chat.</p>
        </div>
        <span className="source-count">{selectedSources.length} sources selected</span>
      </div>

      {error !== undefined && (
        <div className="inline-error" role="alert">
          <p>{error}</p>
          <button
            className="text-button"
            onClick={() => {
              setError(undefined);
            }}
            type="button"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="document-layout">
        <div className="document-main">
          <form
            className="upload-card"
            onSubmit={(event) => {
              void handleUpload(event);
            }}
          >
            <div className="upload-copy">
              <span className="upload-icon" aria-hidden="true">↑</span>
              <div>
                <strong>Add a source</strong>
                <p>PDF, PNG, JPEG, or WebP · maximum 25 MB</p>
              </div>
            </div>
            <label className="field">
              <span>Document title</span>
              <input maxLength={500} name="documentTitle" placeholder="Quarterly report" required />
            </label>
            <label className="file-field">
              <span>
                {uploading ? `Uploading ${uploadProgress.toString()}%` : "Choose file"}
              </span>
              <input
                accept="application/pdf,image/png,image/jpeg,image/webp"
                disabled={uploading}
                name="documentFile"
                required
                type="file"
              />
            </label>
            {uploading && (
              <progress aria-label="Upload progress" max={100} value={uploadProgress} />
            )}
            <Button disabled={uploading} type="submit">
              {uploading ? "Uploading…" : "Upload and process"}
            </Button>
          </form>

          <div className="document-list" aria-busy={loading}>
            {loading && <p className="empty-state">Loading documents…</p>}
            {!loading && documents.length === 0 && (
              <div className="empty-state">
                <strong>Your library is empty</strong>
                <p>Upload the first source for this workspace.</p>
              </div>
            )}
            {documents.map((document) => {
              const job = jobStates[document.id];
              const canSelect = document.status === "ready";
              return (
                <article className="document-row" key={document.id}>
                  <label className="source-toggle">
                    <input
                      aria-label={`Use ${document.title} as source`}
                      checked={selectedSources.includes(document.id)}
                      disabled={!canSelect}
                      onChange={() => {
                        toggleSource(document.id);
                      }}
                      type="checkbox"
                    />
                  </label>
                  <span className="document-type" aria-hidden="true">
                    {document.media_type === "application/pdf" ? "PDF" : "IMG"}
                  </span>
                  <div className="document-info">
                    <div>
                      <strong>{document.title}</strong>
                      <span className={`document-status document-status--${document.status}`}>
                        {document.status}
                      </span>
                    </div>
                    <small>
                      {document.source_filename ?? "Uploaded source"} · v{document.current_version_number}
                    </small>
                    {job !== undefined && (
                      <div className="job-progress">
                        <progress max={100} value={job.progress_percent} />
                        <span>{job.stage} · {job.progress_percent}%</span>
                        {job.failure_code !== null && <strong>{job.failure_code}</strong>}
                      </div>
                    )}
                  </div>
                  <div className="document-actions">
                    <button
                      className="text-button"
                      onClick={() => {
                        setPreviewId(document.id);
                      }}
                      type="button"
                    >
                      Details
                    </button>
                    {job !== undefined && !isTerminal(job) ? (
                      <button
                        className="text-button"
                        onClick={() => void handleCancel(document.id, job.id)}
                        type="button"
                      >
                        Cancel
                      </button>
                    ) : (
                      <button className="text-button" onClick={() => void handleReindex(document)} type="button">
                        Reindex
                      </button>
                    )}
                    {deleteConfirmation === document.id ? (
                      <button className="danger-button" onClick={() => void handleDelete(document.id)} type="button">
                        Confirm delete
                      </button>
                    ) : (
                      <button
                        className="text-button"
                        onClick={() => {
                          setDeleteConfirmation(document.id);
                        }}
                        type="button"
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </div>

        <aside className="document-preview" aria-labelledby="preview-heading">
          <p className="eyebrow">Source details</p>
          <h3 id="preview-heading">{preview?.title ?? "Select a document"}</h3>
          {preview === undefined ? (
            <p>Open a document to inspect its source metadata and processing state.</p>
          ) : (
            <dl>
              <div><dt>File</dt><dd>{preview.source_filename ?? "—"}</dd></div>
              <div><dt>Media</dt><dd>{preview.media_type ?? "—"}</dd></div>
              <div><dt>Size</dt><dd>{formatBytes(preview.size_bytes)}</dd></div>
              <div><dt>Version</dt><dd>{preview.current_version_number}</dd></div>
              <div><dt>Upload</dt><dd>{preview.upload_status ?? "—"}</dd></div>
            </dl>
          )}
        </aside>
      </div>
    </section>
  );
}

function isTerminal(job: IngestionJob): boolean {
  return job.status === "completed" || job.status === "failed" || job.status === "cancelled";
}

function errorMessage(caught: unknown, fallback: string): string {
  return caught instanceof ApiRequestError ? caught.message : fallback;
}

function formatBytes(value: number | null): string {
  if (value === null) {
    return "—";
  }
  if (value < 1024) {
    return `${value.toString()} B`;
  }
  return `${(value / 1_048_576).toFixed(1)} MB`;
}
